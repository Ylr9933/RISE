"""Score an isolated PRODUCT prompt with Harbor's own task verifier.

This scorer is outside the editable tree. For every candidate it sends the candidate
`harness/prompt.md` as `--agent-kwarg prompt_path=...`, uses a fresh job directory, and
accepts only a complete set of per-trial results whose agent metadata attests the exact
prompt digest. An errored or missing trial is *unreadable*, never a zero; an aggregate Harbor
reward bucket can contain errored trial IDs and is deliberately ignored.

The scorer returns one mean to the evolution loop, but retains the per-task results so a
later analyst can distinguish an edit that raised one task from one that moved the suite.
It does not decide acceptance and never lives inside the candidate tree.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

from harness.runner.arms import Tree


class UnreadableEvaluation(RuntimeError):
    """Harbor did not produce a complete, attributable set of trial rewards."""


@dataclass(frozen=True)
class Score:
    mean: float
    rewards: dict[str, list[float]]
    job_dir: Path
    prompt_sha256: str

    def as_dict(self) -> dict:
        return {"mean": self.mean, "rewards": self.rewards,
                "job_dir": str(self.job_dir), "prompt_sha256": self.prompt_sha256}


def read_job(job_dir: Path, *, task_names: tuple[str, ...], attempts: int,
             prompt_sha256: str) -> Score:
    """Fail closed on errors, missing results, duplicates, or a wrong candidate prompt."""
    rewards: dict[str, list[float]] = {t: [] for t in task_names}
    seen: set[str] = set()
    for path in sorted(job_dir.rglob("result.json")):
        try:
            result = json.loads(path.read_text())
        except (OSError, ValueError) as exc:
            raise UnreadableEvaluation(f"malformed Harbor result {path}: {exc}") from exc
        if not isinstance(result, dict) or not result.get("task_name"):
            continue  # Harbor aggregate can double-list errored trials as reward=0.
        name = result["task_name"]
        if name not in rewards:
            raise UnreadableEvaluation(f"unexpected task {name!r} in {job_dir}")
        trial = result.get("trial_name")
        if not trial or trial in seen:
            raise UnreadableEvaluation(f"missing or duplicate trial ID {trial!r}")
        seen.add(trial)
        if result.get("exception_info"):
            error = (result["exception_info"] or {}).get("exception_type", "unknown")
            raise UnreadableEvaluation(f"{name}: {error}; not a scored zero")
        verifier = result.get("verifier_result") or {}
        reward = (verifier.get("rewards") or {}).get("reward")
        if reward is None:
            raise UnreadableEvaluation(f"{name}: missing verifier reward")
        if not isinstance(reward, (int, float)) or not 0 <= reward <= 1:
            raise UnreadableEvaluation(f"{name}: invalid reward {reward!r}")
        metadata = (result.get("agent_result") or {}).get("metadata") or {}
        if metadata.get("candidate_prompt_sha256") != prompt_sha256:
            raise UnreadableEvaluation(
                f"{name}: candidate prompt digest did not match evaluated agent")
        rewards[name].append(float(reward))
    for name, values in rewards.items():
        if len(values) != attempts:
            raise UnreadableEvaluation(
                f"{name}: {len(values)} scored trial(s), expected exactly {attempts}")
    all_rewards = [r for values in rewards.values() for r in values]
    return Score(sum(all_rewards) / len(all_rewards), rewards, job_dir, prompt_sha256)


class HarborScorer:
    """A callable scorer for a fixed task set, attempts and immutable Harbor registry."""

    def __init__(self, *, registry: Path, dataset: str, task_names: tuple[str, ...],
                 attempts: int, jobs_root: Path, harbor_executable: str = "harbor",
                 concurrency: int = 1, timeout_s: int = 7200):
        if not task_names or len(set(task_names)) != len(task_names) or attempts < 1:
            raise ValueError("a scorer needs distinct task names and positive attempts")
        self.registry = registry.resolve()
        self.dataset = dataset
        self.task_names = task_names
        self.attempts = attempts
        self.jobs_root = jobs_root.resolve()
        self.harbor_executable = harbor_executable
        self.concurrency = concurrency
        self.timeout_s = timeout_s
        self.results: list[Score] = []

    def evaluate(self, tree: Tree) -> Score:
        candidate = tree.root / "harness/prompt.md"
        prompt = candidate.resolve()
        if candidate.is_symlink() or not prompt.is_file() or not prompt.is_relative_to(tree.root.resolve()):
            raise UnreadableEvaluation("candidate PRODUCT prompt is absent or outside tree")
        digest = hashlib.sha256(prompt.read_bytes()).hexdigest()
        job_dir = self.jobs_root / uuid.uuid4().hex
        if job_dir.exists():
            raise UnreadableEvaluation("evaluation directory already exists")
        job_dir.mkdir(parents=True)
        command = [self.harbor_executable, "run", "-d", self.dataset,
                   "--registry-path", str(self.registry),
                   "--agent-import-path", "harness.agent:HarnessAgent",
                   "--agent-kwarg", f"prompt_path={prompt}",
                   "--jobs-dir", str(job_dir), "--n-attempts", str(self.attempts),
                   "--n-concurrent", str(self.concurrency), "--quiet", "--no-delete"]
        for task in self.task_names:
            command += ["--task-name", task]
        env = os.environ.copy()
        repo = Path(__file__).resolve().parents[2]
        env["PYTHONPATH"] = os.pathsep.join(
            [str(repo), str(repo / "src"), env.get("PYTHONPATH", "")])
        try:
            process = subprocess.run(command, capture_output=True, text=True,
                                     timeout=self.timeout_s, env=env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise UnreadableEvaluation(f"Harbor could not finish: {type(exc).__name__}") from exc
        if process.returncode != 0:
            raise UnreadableEvaluation(
                f"Harbor exited {process.returncode}: {(process.stderr or '')[-300:]}")
        score = read_job(job_dir, task_names=self.task_names,
                         attempts=self.attempts, prompt_sha256=digest)
        self.results.append(score)
        return score

    def __call__(self, tree: Tree) -> float:
        return self.evaluate(tree).mean
