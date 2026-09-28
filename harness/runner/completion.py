"""Completion gate: the runner, not the model, decides whether a code task is done.

## The observed failure

On a real TB2 task the agent ran a test command, wrote the target file again, then emitted
`done` with the explanation "the final regression tests passed". The verifier correctly
scored zero: no tests had run after the final write, and the file did not exist. The model's
claim of completion is not evidence of completion.

The runner cannot see the benchmark's private verifier -- that is deliberately held fixed
and out of the editable tree -- but it can enforce the weaker condition the prompt already
promises: **after the last explicit file write, the agent must run a verification command that
exits zero**. If it writes again, the evidence is stale and the gate closes again. This does
not prove the solution is right; only the platform's verifier does that. It stops the specific
failure we observed, where a model reported tests passing without having run them after its
last edit.

The check is deliberately in RUNNER, not PRODUCT, because the tested agent must not be able
to edit its own judge. It is deliberately narrow: `done` is still the model's decision, but a
claim without evidence becomes a user turn that asks it to verify after its last write.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Commands that commonly change tracked files or repository state. This is deliberately
#: conservative and task-agnostic rather than pretending to sandbox arbitrary shell syntax:
#: the benchmark verifier remains authoritative, but the gate must not miss a `git merge`
#: simply because it is issued through `exec` instead of `write`.
_MUTATION_COMMAND = re.compile(
    r"(?:^|[;&|\s])(?:git\s+(?:merge|checkout|switch|reset|cherry-pick|rebase|apply|"
    r"am|commit|revert|restore|pull|stash\s+(?:pop|apply))(?=\s|$)|"
    r"(?:sed|perl)\s+-[^\n]*i\b|"
    r"(?:tee|cp|mv|rm|touch|install|patch)\s+|"
    r"(?:cat|printf|echo)\b[^\n]*>+\s*|"
    r"apply_patch\b|"
    r"python\S*\s+-c\b)", re.IGNORECASE)

#: Recognised verification commands. Tests count for code tasks; successful git inspection
#: counts for repository-recovery tasks such as `fix-git`, where the benchmark has no test
#: suite to run. This checks that the agent inspected the result after mutation, not that the
#: command's output proves correctness -- Harbor's private verifier remains authoritative.
_VERIFY_COMMAND = re.compile(
    r"(?:^|[;&|\s])(?:pytest(?:\s|$)|python\S*\s+\S*test\S*|"
    r"python\S*\s+-m\s+unittest|unittest(?:\s|$)|"
    r"npm\s+test|pnpm\s+test|yarn\s+test|cargo\s+test|go\s+test|"
    r"make\s+(?:test|check)|tox(?:\s|$)|"
    r"git\s+(?:status|log|show|diff|reflog|fsck|rev-parse)\b)",
    re.IGNORECASE,
)


@dataclass
class CompletionGate:
    """The last mutation and the last successful verification-like command."""

    last_write_step: int | None = None
    last_verified_step: int | None = None
    verification_command: str | None = None

    def observe(self, *, step: int, action: str, command: str,
                exit_code: int | None) -> None:
        """Update evidence from one action, after it has actually run.

        An explicit `write` or a recognized shell mutation invalidates earlier verification.
        A successful test-like command after that mutation re-establishes it; for repository
        tasks, a successful Git inspection also counts, because those tasks often have no test
        suite. Reads and other actions change neither. A failing check is not evidence, and a
        check that passed before the final mutation is stale.
        """
        mutated = action == "write" or (action == "exec" and bool(
            _MUTATION_COMMAND.search(command)))
        if mutated:
            self.last_write_step = step
            self.last_verified_step = None
            self.verification_command = None
            return
        if action != "exec":
            return
        if exit_code == 0 and _VERIFY_COMMAND.search(command):
            self.last_verified_step = step
            self.verification_command = command

    def blocker(self) -> str | None:
        """Why `done` cannot yet be accepted, or None when the gate is open.

        No explicit writes means no code-edit verification is required: the task may be a
        read-only answer. Once the agent writes, though, an earlier test cannot authorize a
        later file change.
        """
        if self.last_write_step is None:
            return None
        if self.last_verified_step is None or self.last_verified_step <= self.last_write_step:
            return (f"you last wrote a file at step {self.last_write_step}, and there is no "
                    "successful test command after that write. Run the task's tests now; "
                    "if you edit anything afterward, run them again before saying done")
        return None

    def as_dict(self) -> dict:
        return {"last_write_step": self.last_write_step,
                "last_verified_step": self.last_verified_step,
                "verification_command": self.verification_command,
                "open": self.blocker() is None}
