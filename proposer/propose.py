"""The proposal mechanism: ask the search model for edits, and read them back as edits.

## What this file is, in the experiment's terms

It is GENERATOR-layer code, so the wider arm may rewrite it and the narrower arm may not. That
is the manipulation. Nothing here decides whether an edit is *allowed* -- the runner does that
on the resolved file, and this module's own path list is advice to the model rather than a
boundary, because a boundary a proposal can edit is not a boundary.

## The three things measured about this endpoint, and why the code depends on them

`gpt-6-luna` at the tu-zi endpoint was measured to satisfy the three requirements a proposer
has: it accepts a long prompt (45,000 characters), it emits a parseable JSON object at
`max_tokens=20000`, and it does not need Anthropic's cache-control extension. All three are
relied on here rather than re-derived, so a change in any of them fails at the first proposal
rather than halfway through a run.

## Why a bad reply is a retry and a bad *edit* is not

A reply that does not parse is worth retrying: the model has produced prose around its object
or been truncated, and a second attempt usually differs. An edit that parses but names a
forbidden path is not worth retrying -- the runner will refuse it, and the refusal is data the
proposer should see. So parsing retries and scope does not, and the two failures are different
types.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from harness.runner.arms import Edit
from proposer import history as history_module

HERE = Path(__file__).resolve().parent
PROMPT_PATH = HERE / "prompt.md"
STRATEGY_PATH = HERE / "strategy.json"

#: Attempts at getting a parseable object before the round is abandoned. Three, because the
#: failure is usually truncation or surrounding prose and both are stochastic; beyond three
#: the model is not going to produce one and the round is better spent elsewhere.
PARSE_ATTEMPTS = 3


class ProposalFailed(RuntimeError):
    """The proposer could not produce edits. Distinct from producing refused ones."""


@dataclass(frozen=True)
class Proposal:
    """One round's proposal: the hypothesis and the edits."""

    hypothesis: str
    edits: tuple[Edit, ...]
    attempts: int = 1

    def as_dict(self) -> dict:
        return {"hypothesis": self.hypothesis, "attempts": self.attempts,
                "edits": [{"path": e.path, "digest": e.digest} for e in self.edits]}


def load_strategy(path: Path | None = None) -> dict:
    return json.loads((path or STRATEGY_PATH).read_text())


def first_edits_object(text: str) -> dict | None:
    """The first JSON object in a reply that has an `edits` key.

    Scanning for the first object that *has* the key rather than the first object at all,
    because a model that thinks out loud in JSON -- `{"thinking": "..."}` before its answer --
    would otherwise have its scratchpad parsed as the proposal.
    """
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text[index:])
        except ValueError:
            continue
        if isinstance(value, dict) and "edits" in value:
            return value
    return None


def to_edits(obj: dict, *, in_scope: tuple[str, ...] | None = None) -> tuple[Edit, ...]:
    """The edits in a parsed proposal.

    Raises on a malformed shape rather than skipping the bad entries: an edit silently
    dropped is a round that did less than the proposer asked for, and the record would then
    disagree with the transcript about what was proposed.

    `in_scope` is not enforced here. A path outside it is passed through so the runner refuses
    it and the refusal reaches the proposer as a fact about the round -- enforcing it here
    would make an out-of-scope proposal look like it was never made.
    """
    raw = obj.get("edits")
    if not isinstance(raw, list) or not raw:
        raise ProposalFailed(f"'edits' must be a non-empty list, got {type(raw).__name__}")
    edits: list[Edit] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ProposalFailed(f"an edit must be an object, got {type(entry).__name__}")
        path, content = entry.get("path"), entry.get("content")
        if not isinstance(path, str) or not path.strip():
            raise ProposalFailed("an edit is missing 'path'")
        if not isinstance(content, str):
            raise ProposalFailed(f"{path}: 'content' must be a string")
        edits.append(Edit(path, content))
    return tuple(edits)


class Proposer:
    """The generator layer's entry point, matching the loop's `Proposer` protocol."""

    def __init__(self, *, model: str, base_url: str, api_key: str,
                 tree_root: Path | None = None, timeout: float = 300.0):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        # A treatment that writes to an isolated tree must change the *running* proposer.
        # Executable Python is fixed; only prompt text and the history mode are live.
        self.tree_root = tree_root.resolve() if tree_root is not None else None
        self._fixed_strategy = load_strategy()
        self.last_mode: str | None = None

    def _resources(self) -> tuple[dict, str]:
        if self.tree_root is None:
            raise ProposalFailed("proposer is not bound to an isolated candidate tree")
        strategy_path = self.tree_root / "proposer/strategy.json"
        prompt_path = self.tree_root / "proposer/prompt.md"
        if (not strategy_path.is_file() or not prompt_path.is_file()
                or strategy_path.is_symlink() or prompt_path.is_symlink()):
            raise ProposalFailed("candidate tree is missing or symlinks proposer resources")
        try:
            strategy = json.loads(strategy_path.read_text())
        except (ValueError, TypeError) as exc:
            raise ProposalFailed(f"candidate strategy is not JSON: {exc}") from exc
        # Only history conditioning is part of the registered intervention. Other knobs
        # (model budget, temperature, paths) remain pinned across the two arms.
        key = "history_conditioning"
        for name, value in self._fixed_strategy.items():
            if name != key and strategy.get(name) != value:
                raise ProposalFailed(f"candidate changed held-fixed strategy field {name}")
        mode = strategy.get(key)
        if mode not in history_module.MODES:
            raise ProposalFailed(f"invalid history conditioning {mode!r}")
        self.last_mode = mode
        return strategy, prompt_path.read_text()

    # -- the loop's protocol -------------------------------------------------------

    def propose(self, *, history: list[dict], tree: dict[str, str],
                round_index: int) -> list[Edit]:
        """One round's edits.

        Reads the conditioning mode from the strategy *each round* rather than caching it at
        construction. That is what makes the deficit a switch the run can flip: a mode read
        once at startup would still be adaptive after the ablation was installed, and the
        control would report a cost of zero for a reason that has nothing to do with the
        generator.
        """
        strategy, prompt = self._resources()
        mode = strategy["history_conditioning"]
        conditioning = history_module.condition(history, mode=mode)
        system = self._system(strategy, conditioning, tree, prompt)
        user = (f"Round {round_index}. Propose one change.\n\n"
                f"```json\n{json.dumps(_tree_digest(tree), indent=1)}\n```")

        last_error = ""
        for attempt in range(1, PARSE_ATTEMPTS + 1):
            reply = self._ask(system, user, max_tokens=int(strategy.get("max_tokens", 20000)),
                              temperature=float(strategy.get("temperature", 0.7)))
            obj = first_edits_object(reply)
            if obj is None:
                last_error = "reply contained no JSON object with an 'edits' key"
                user = (f"{user}\n\nYour last reply was unusable: {last_error}. Reply with a "
                        "single JSON object having 'hypothesis' and 'edits'.")
                continue
            try:
                edits = to_edits(obj, in_scope=tuple(strategy.get("paths_in_scope", ())))
            except ProposalFailed as exc:
                last_error = str(exc)
                user = (f"{user}\n\nYour last reply was unusable: {last_error}. Reply with a "
                        "single JSON object having 'hypothesis' and 'edits'.")
                continue
            return list(edits)
        raise ProposalFailed(f"no usable proposal in {PARSE_ATTEMPTS} attempts: {last_error}")

    # -- internals -----------------------------------------------------------------

    def _system(self, strategy: dict, conditioning: str, tree: dict[str, str],
                body: str) -> str:
        scope = strategy.get("paths_in_scope", [])
        return (f"{body}\n\n{conditioning}\n\n"
                f"## Paths\n\n"
                + "\n".join(f"- `{p}`" for p in scope)
                + f"\n\n## Current files\n\n{json.dumps(_tree_digest(tree), indent=1)}")

    def _ask(self, system: str, user: str, *, max_tokens: int,
             temperature: float) -> str:
        payload = {"model": self.model, "max_tokens": max_tokens,
                   "temperature": temperature,
                   "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": user}]}
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json"},
            method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            raise ProposalFailed(
                f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}") from exc
        except Exception as exc:  # noqa: BLE001
            raise ProposalFailed(f"{type(exc).__name__}: {exc}") from exc
        try:
            return body["choices"][0]["message"]["content"] or ""
        except Exception as exc:  # noqa: BLE001
            raise ProposalFailed(f"response envelope did not parse: {exc}") from exc


def _tree_digest(tree: dict[str, str]) -> dict[str, str]:
    """The tree as the proposer sees it, truncated per file.

    Truncated because the whole tree at 20k tokens would leave no room for the reply, and
    because the files that matter are short. The marker says a file was cut, so a proposer
    does not conclude that a file it is editing ends mid-line.
    """
    out: dict[str, str] = {}
    for path, content in sorted(tree.items()):
        if len(content) <= 4000:
            out[path] = content
        else:
            out[path] = (content[:2000]
                         + f"\n[... {len(content) - 4000} characters omitted ...]\n"
                         + content[-2000:])
    return out
