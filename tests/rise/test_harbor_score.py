"""A candidate PRODUCT prompt must be the prompt Harbor actually evaluates."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness.runner.arms import Tree
from harness.runner.harbor_score import HarborScorer, UnreadableEvaluation, read_job


def _trial(job: Path, name: str, trial: str, reward: float | None, digest: str,
           exception: str | None = None):
    directory = job / trial
    directory.mkdir(parents=True)
    (directory / "result.json").write_text(json.dumps({
        "task_name": name, "trial_name": trial,
        "exception_info": {"exception_type": exception} if exception else None,
        "verifier_result": {"rewards": {"reward": reward}},
        "agent_result": {"metadata": {"candidate_prompt_sha256": digest}},
    }))


def test_read_job_accepts_exactly_the_expected_trials_and_prompt(tmp_path):
    _trial(tmp_path, "task-a", "a1", 0.0, "digest")
    _trial(tmp_path, "task-a", "a2", 1.0, "digest")
    (tmp_path / "result.json").write_text(json.dumps({"stats": {"reward_stats": "ignored"}}))
    score = read_job(tmp_path, task_names=("task-a",), attempts=2,
                     prompt_sha256="digest")
    assert score.mean == 0.5 and score.rewards == {"task-a": [0.0, 1.0]}


def test_read_job_rejects_an_error_even_if_an_aggregate_calls_it_zero(tmp_path):
    _trial(tmp_path, "task-a", "a1", None, "digest", exception="AgentTimeoutError")
    (tmp_path / "result.json").write_text(json.dumps({
        "stats": {"evals": {"agent": {"reward_stats": {"reward": {"0.0": ["a1"]}}}}}
    }))
    with pytest.raises(UnreadableEvaluation, match="not a scored zero"):
        read_job(tmp_path, task_names=("task-a",), attempts=1,
                 prompt_sha256="digest")


def test_wrong_or_missing_candidate_prompt_cannot_be_scored(tmp_path):
    _trial(tmp_path, "task-a", "a1", 1.0, "wrong")
    with pytest.raises(UnreadableEvaluation, match="digest"):
        read_job(tmp_path, task_names=("task-a",), attempts=1,
                 prompt_sha256="correct")
    with pytest.raises(UnreadableEvaluation, match="exactly 2"):
        read_job(tmp_path, task_names=("task-a",), attempts=2,
                 prompt_sha256="wrong")


def test_scorer_passes_candidate_prompt_and_uses_fresh_jobs(tmp_path, monkeypatch):
    root = tmp_path / "candidate"
    prompt = root / "harness/prompt.md"
    prompt.parent.mkdir(parents=True)
    prompt.write_text("FIRST PRODUCT PROMPT")
    registry = tmp_path / "registry.json"
    registry.write_text("[]")
    seen: list[list[str]] = []

    def fake_harbor(command, *, capture_output, text, timeout, env):
        seen.append(command)
        job = Path(command[command.index("--jobs-dir") + 1])
        actual = Path(command[command.index("--agent-kwarg") + 1].split("=", 1)[1])
        digest = hashlib.sha256(actual.read_bytes()).hexdigest()
        _trial(job, "task-a", f"a{len(seen)}", float(len(seen) == 2), digest)
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr("harness.runner.harbor_score.subprocess.run", fake_harbor)
    scorer = HarborScorer(registry=registry, dataset="terminal-bench@2.1",
                          task_names=("task-a",), attempts=1,
                          jobs_root=tmp_path / "jobs")
    tree = Tree(root=root)
    assert scorer(tree) == 0.0
    prompt.write_text("SECOND PRODUCT PROMPT")
    assert scorer(tree) == 1.0
    assert len(scorer.results) == 2
    assert scorer.results[0].prompt_sha256 != scorer.results[1].prompt_sha256
    assert scorer.results[0].job_dir != scorer.results[1].job_dir
    assert all("--task-name" in cmd and "--agent-kwarg" in cmd for cmd in seen)
