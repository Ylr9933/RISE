"""The runner's completion gate, based on two real task failures.

First, a code agent ran tests, rewrote the file, then claimed it was done; the tests were
stale. Second, the fix-git task merged a commit through `exec`, then claimed completion
without checking the result; the original gate only watched the explicit `write` action and
let this through. These tests pin both paths, while Harbor's private verifier remains the
final authority on correctness.
"""
from __future__ import annotations

from harness.runner.completion import CompletionGate


def test_done_is_open_without_mutations_for_read_only_tasks():
    gate = CompletionGate()
    assert gate.blocker() is None


def test_explicit_write_requires_a_successful_check_afterward():
    gate = CompletionGate()
    gate.observe(step=2, action="write", command="/app/solution.py", exit_code=0)
    assert "step 2" in gate.blocker()


def test_a_test_before_the_last_write_is_stale():
    gate = CompletionGate()
    gate.observe(step=1, action="exec", command="python3 /app/test_solution.py", exit_code=0)
    gate.observe(step=3, action="write", command="/app/solution.py", exit_code=0)
    assert gate.blocker() is not None


def test_failed_test_does_not_open_the_gate():
    gate = CompletionGate()
    gate.observe(step=1, action="write", command="/app/solution.py", exit_code=0)
    gate.observe(step=2, action="exec", command="python3 /app/test_solution.py", exit_code=1)
    assert gate.blocker() is not None


def test_successful_test_after_the_last_write_opens_the_gate():
    gate = CompletionGate()
    gate.observe(step=1, action="write", command="/app/solution.py", exit_code=0)
    gate.observe(step=2, action="exec", command="python3 /app/test_solution.py", exit_code=0)
    assert gate.blocker() is None
    assert gate.as_dict()["last_verified_step"] == 2


def test_a_new_write_recloses_the_gate():
    gate = CompletionGate()
    gate.observe(step=1, action="write", command="/app/solution.py", exit_code=0)
    gate.observe(step=2, action="exec", command="pytest -q", exit_code=0)
    assert gate.blocker() is None
    gate.observe(step=3, action="write", command="/app/solution.py", exit_code=0)
    assert gate.blocker() is not None


def test_git_merge_via_exec_is_a_mutation_not_an_ordinary_command():
    """The actual fix-git loophole: merge changes the repository, but is issued through
    `exec`, so a gate watching only the explicit `write` action lets it through."""
    gate = CompletionGate()
    gate.observe(step=4, action="exec", command="git merge --no-ff recovered", exit_code=0)
    assert "step 4" in gate.blocker()


def test_git_merge_base_is_inspection_not_a_merge_mutation():
    """The prefix `git merge` also appears in the read-only `git merge-base` command; matching
    only the prefix creates a false mutation and wastes a final verification turn."""
    gate = CompletionGate()
    gate.observe(step=1, action="exec", command="git merge-base master recovered", exit_code=0)
    assert gate.last_write_step is None


def test_git_inspection_after_merge_opens_a_repository_recovery_task():
    """Fix-git has no test suite to run. A successful status/log inspection verifies the
    resulting state, but only after the merge, and the platform verifier still decides
    whether the state is correct."""
    gate = CompletionGate()
    gate.observe(step=4, action="exec", command="git merge --no-ff recovered", exit_code=0)
    gate.observe(step=5, action="exec", command="git status --short --branch && git log -4", exit_code=0)
    assert gate.blocker() is None
    assert gate.as_dict()["verification_command"].startswith("git status")


def test_later_repository_mutation_invalidates_git_inspection():
    gate = CompletionGate()
    gate.observe(step=4, action="exec", command="git merge recovered", exit_code=0)
    gate.observe(step=5, action="exec", command="git status --short", exit_code=0)
    assert gate.blocker() is None
    gate.observe(step=6, action="exec", command="git reset --hard HEAD~1", exit_code=0)
    assert gate.blocker() is not None


def test_only_recognized_verification_commands_count():
    gate = CompletionGate()
    gate.observe(step=1, action="write", command="/app/solution.py", exit_code=0)
    gate.observe(step=2, action="exec", command="python3 /app/solution.py", exit_code=0)
    assert gate.blocker() is not None


def test_verification_command_must_succeed():
    for command in ("pytest -q", "python3 /app/test_outputs.py", "npm test",
                    "cargo test", "go test ./..."):
        gate = CompletionGate()
        gate.observe(step=1, action="write", command="solution", exit_code=0)
        gate.observe(step=2, action="exec", command=command, exit_code=0)
        assert gate.blocker() is None, command


def test_reads_and_non_test_commands_do_not_open_the_gate():
    gate = CompletionGate()
    gate.observe(step=1, action="write", command="solution", exit_code=0)
    gate.observe(step=2, action="read", command="solution", exit_code=0)
    gate.observe(step=3, action="exec", command="ls -la", exit_code=0)
    assert gate.blocker() is not None


def test_gate_record_is_serializable():
    gate = CompletionGate()
    gate.observe(step=1, action="write", command="solution", exit_code=0)
    assert gate.as_dict() == {
        "last_write_step": 1,
        "last_verified_step": None,
        "verification_command": None,
        "open": False,
    }
