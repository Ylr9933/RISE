"""The harness under test: a terminal agent Harbor can run, and the thing the arms edit.

## Why this is small

This file is the object of study. Its size is a measurement decision: the wider arm's claim
is that editing the proposal mechanism does something headroom cannot explain, and that
claim is only legible if a reader can hold the harness in their head. A scaffold with a
plugin system would make "the harness improved" impossible to check.

## Why the prompt and tools are files rather than strings

The search role writes text. If the harness's behaviour lived entirely in this Python
module, a PRODUCT-layer edit would mean rewriting code, and the difference between the arms
would be confounded with the difference between "edits prose" and "edits code". So the
system prompt is `harness/prompt.md` and the tool block is rendered from `harness/tools.py`,
and both are read at run time.

## The loop, and its two budgets

    look at the instruction
    ask the policy for one action
    execute it, feed the result back
    stop on `done`, on the step budget, or on the wall-clock budget

The step budget exists because a terminal agent can loop forever on a task it cannot do, and
a run that never returns is not a zero -- it is a missing observation, which is worse. The
wall-clock budget exists for the same reason and is enforced by Harbor as well, so a hung
container does not hold a slot.

## What this file must not do

It must not score itself. The task's tests are run by the platform, after this loop has
exited, and this file never sees the result. A harness that could read its own score would
make the score a thing the treatment can edit, which is the hazard `probe.layers` names.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from harness import parse
from harness.runner.completion import CompletionGate

#: Where the harness reads its own text from. Resolved relative to this file so a copied
#: tree still finds its prompt, and so the editable tree is self-contained.
HERE = Path(__file__).resolve().parent
PROMPT_PATH = HERE / "prompt.md"

#: Steps and seconds per episode. Both are budgets on failure, not on success: a task the
#: agent can do finishes well inside them, and a task it cannot gets a scored zero instead
#: of an unreturned run.
STEP_BUDGET = 40
WALL_CLOCK_BUDGET_S = 900

#: The frozen policy. Named for this project so an un-migrated environment cannot silently
#: point the agent at a different model -- the arms must share a model, and a harness score
#: changes by more than a factor of two with the model under it.
POLICY_MODEL_ENV = "RISE_POLICY_MODEL"
POLICY_BASE_URL_ENV = "RISE_POLICY_BASE_URL"
POLICY_API_KEY_ENV = "RISE_POLICY_API_KEY"
DEFAULT_POLICY_MODEL = "deepseek-flash"
DEFAULT_POLICY_BASE_URL = "https://api.deepseek.com"

MAX_TOKENS = 4096

#: Turns of conversation kept, besides the task itself. The first draft of this loop
#: replaced the single user message with each tool result rather than accumulating, so the
#: task instruction vanished after the first call -- the agent knew what to do at step 0 and
#: by step 15 reported that no task had been given. Bounded because a forty-step episode with
#: long observations would otherwise grow without limit, and the bound is stated to the model
#: rather than applied silently: an agent that cannot see that turns were dropped will
#: conclude it never tried something.
HISTORY_KEPT = 8

#: Consecutive transport failures tolerated before the episode ends. One is worth retrying
#: -- gateways drop connections -- but a policy that is unreachable will not become
#: reachable by spending the remaining step budget on it, and a run that ends with "the
#: policy was down" is a missing observation rather than a zero.
MAX_POLICY_FAILURES = 3


class PolicyUnavailable(RuntimeError):
    """The policy could not be reached. Distinct from a bad reply, which is a turn."""


class HarnessAgent(BaseAgent):
    """The terminal agent under test."""

    @staticmethod
    def name() -> str:
        return "rise-harness"

    def version(self) -> str:
        return "0.1.0"

    def __init__(self, *args, prompt_path: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        # The runner supplies the isolated candidate prompt through Harbor's --agent-kwarg.
        # Default is only for an explicitly unmodified baseline smoke test.
        self.prompt_path = Path(prompt_path).resolve() if prompt_path else PROMPT_PATH
        if prompt_path and not self.prompt_path.is_file():
            raise ValueError(f"candidate prompt does not exist: {self.prompt_path}")
        self.model = os.environ.get(POLICY_MODEL_ENV, DEFAULT_POLICY_MODEL)
        self.base_url = os.environ.get(POLICY_BASE_URL_ENV,
                                      DEFAULT_POLICY_BASE_URL).rstrip("/")
        self.api_key = os.environ.get(POLICY_API_KEY_ENV, "")
        self.transcript: list[str] = []

    # -- setup ---------------------------------------------------------------------

    async def setup(self, environment: BaseEnvironment) -> None:
        """Nothing to install: the loop runs here, not in the container.

        Stated rather than left empty because the alternative -- shipping the agent into the
        container -- would put the harness inside the thing it is being scored on, and the
        task's tests run in there.
        """
        return

    # -- the loop ------------------------------------------------------------------

    async def run(self, instruction: str, environment: BaseEnvironment,
                  context: AgentContext) -> None:
        system = self._system_prompt()
        prompt_digest = hashlib.sha256(self.prompt_path.read_bytes()).hexdigest()
        messages: list[dict] = [
            {"role": "system", "content": system},
            {"role": "user", "content": f"Task:\n\n{instruction}"},
        ]
        started = time.time()
        in_tokens = out_tokens = 0
        completion = CompletionGate()

        failures = 0
        for step in range(STEP_BUDGET):
            if time.time() - started > WALL_CLOCK_BUDGET_S:
                self.transcript.append(
                    f"[stopped at step {step}: wall-clock budget "
                    f"{WALL_CLOCK_BUDGET_S}s exhausted]")
                break

            try:
                reply, usage = self._ask(messages)
                failures = 0
            except PolicyUnavailable as exc:
                # Counted and bounded rather than retried indefinitely: an unreachable
                # policy does not become reachable by spending the step budget on it, and
                # the difference between "the model could not do the task" and "the model
                # was down" has to survive into the record.
                failures += 1
                self.transcript.append(f"[step {step}] policy unavailable: {exc}")
                if failures >= MAX_POLICY_FAILURES:
                    self.transcript.append(
                        f"[stopped at step {step}: {failures} consecutive policy failures]")
                    context.metadata = {"steps": len(self.transcript),
                                        "model": self.model,
                                        "aborted": "policy_unavailable"}
                    self._write_transcript()
                    return
                continue
            in_tokens += usage.get("prompt_tokens", 0) or 0
            out_tokens += usage.get("completion_tokens", 0) or 0

            messages.append({"role": "assistant", "content": reply})
            parsed = parse.parse(reply)
            if not parsed.ok:
                messages.append({"role": "user",
                                 "content": parse.problem_turn(parsed.complaint or "")})
                self.transcript.append(f"[step {step}] unusable reply: {parsed.complaint}")
                _trim(messages)
                continue

            action = parsed.action
            assert action is not None
            if action.is_terminal:
                blocker = completion.blocker()
                if blocker:
                    self.transcript.append(f"[step {step}] done refused: {blocker}")
                    messages.append({"role": "user", "content": blocker})
                    _trim(messages)
                    continue
                self.transcript.append(f"[step {step}] done: {action.thought}")
                break

            exit_code, stdout, stderr = await self._act(action, environment)
            completion.observe(step=step, action=action.kind,
                               command=action.command, exit_code=exit_code)
            messages.append({"role": "user",
                             "content": parse.result_turn(
                                 action, exit_code, parse.observe(stdout),
                                 parse.observe(stderr))})
            self.transcript.append(
                f"[step {step}] {action.kind} exit={exit_code}: {action.command[:200]}")
            _trim(messages)

        context.n_input_tokens = in_tokens
        context.n_output_tokens = out_tokens
        context.metadata = {"steps": len(self.transcript), "model": self.model,
                            "candidate_prompt_sha256": prompt_digest}
        self._write_transcript()

    async def _act(self, action, environment: BaseEnvironment
                   ) -> tuple[int | None, str, str]:
        """One action against the container. Never raises: a failed tool is information."""
        if action.kind == "exec":
            result = await environment.exec(action.command, timeout_sec=300)
        elif action.kind == "read":
            result = await environment.exec(f"cat -- {_quote(action.command)}",
                                           timeout_sec=60)
        elif action.kind == "write":
            result = await self._write_file(action.command, action.content, environment)
        else:
            return None, "", ""
        return (getattr(result, "return_code", None),
                getattr(result, "stdout", "") or "",
                getattr(result, "stderr", "") or "")

    async def _write_file(self, path: str, content: str, environment: BaseEnvironment):
        """Write through a heredoc with a quoted delimiter.

        Quoted so the shell does not expand anything inside the content: a solution
        containing `$` or backticks is ordinary, and an unquoted heredoc mangles it in a way
        that looks like the model wrote the wrong code.
        """
        marker = "RISE_EOF_7f3a"
        script = (f"mkdir -p -- $(dirname -- {_quote(path)}) && "
                  f"cat > {_quote(path)} <<'{marker}'\n{content}\n{marker}\n")
        return await environment.exec(script, timeout_sec=120)

    # -- the policy call -----------------------------------------------------------

    def _system_prompt(self) -> str:
        from harness import tools
        body = self.prompt_path.read_text()
        return f"{body}\n\n{tools.describe()}"

    def _ask(self, messages: list[dict]) -> tuple[str, dict]:
        """One policy call. Returns the reply text and the usage block.

        Raises `PolicyUnavailable` on a transport failure. The first draft of this returned
        a well-formed action that ran `true`, which is the worst available behaviour: it
        looks like a step, it costs a step, it does nothing, and the transcript cannot
        distinguish it from the model choosing to do nothing. A bad *reply* is a turn the
        model can correct; an unreachable *policy* is not, so the two are different types.
        """
        payload = {"model": self.model, "max_tokens": MAX_TOKENS,
                   "messages": messages}
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json"},
            method="POST")
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                body = json.loads(response.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:200]
            raise PolicyUnavailable(f"HTTP {exc.code}: {detail}") from exc
        except Exception as exc:  # noqa: BLE001
            raise PolicyUnavailable(f"{type(exc).__name__}: {exc}") from exc
        try:
            choice = body["choices"][0]
            return choice["message"]["content"] or "", body.get("usage", {}) or {}
        except Exception:  # noqa: BLE001
            return "", {}

    def _write_transcript(self) -> None:
        """The harness's own record, written where Harbor puts agent logs.

        Kept because the fourth pre-registered decision rule reads the run's own diff, and a
        transcript is what makes a step sequence auditable rather than summarised.
        """
        try:
            self.logs_dir.mkdir(parents=True, exist_ok=True)
            (self.logs_dir / "harness_transcript.txt").write_text(
                "\n".join(self.transcript) + "\n")
        except Exception:  # noqa: BLE001
            pass


def _quote(value: str) -> str:
    import shlex
    return shlex.quote(value)


def _trim(messages: list[dict]) -> None:
    """Drop the oldest turns in place, keeping the system prompt and the task.

    The task is at index 1 and is never dropped: it is the one thing the conversation cannot
    do without, and the first draft of this loop lost it by accident. Dropped turns are
    replaced by one notice rather than vanishing, because an agent that cannot see that its
    history was cut will conclude it never tried something and repeat work.
    """
    if len(messages) <= HISTORY_KEPT + 2:
        return
    dropped = len(messages) - (HISTORY_KEPT + 2)
    del messages[2:2 + dropped]
    notice = (f"[{dropped} earlier turn(s) omitted to bound the context. The task above "
              f"still stands.]")
    if messages[2].get("content", "").startswith("[") and "omitted" in messages[2].get(
            "content", "")[:80]:
        messages[2] = {"role": "user", "content": notice}
    else:
        messages.insert(2, {"role": "user", "content": notice})
