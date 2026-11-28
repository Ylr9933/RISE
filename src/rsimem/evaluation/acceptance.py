"""Content-free acceptance checks for completed isolated execution phases."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping, Sequence


#: The paired-persistence variant labels PAST-Bench writes when a run asks for a
#: matched ``with``/``without`` comparison.  They are reproduced rather than
#: imported: the names are part of the benchmark's output layout, and this module
#: must stay importable without the vendored benchmark on the path.
PAIRED_PERSISTENCE_VARIANTS: tuple[str, ...] = ("with_persistence", "without_persistence")


def _result_paths(root: Path) -> tuple[Path, ...]:
    """Every ``sequence_results.json`` this phase wrote, in a stable order.

    PAST-Bench resolves its trace root to ``<trace_root>/<variant_label>`` whenever
    a run asks for more than one persistence variant, so the paired protocol --
    which is the one every formal row uses, because ``AblationLift`` needs the
    without-persistence arm -- writes its results one level below the directory the
    caller passes.  Reading only the flat path is therefore not a stricter check but
    a check that never runs: it fails on a run whose results are on disk and
    complete, after the provider has already been paid for.

    Both layouts are accepted because both are real: a single-variant phase writes
    flat, a paired phase writes per variant.  Whichever exists is validated, and a
    paired phase validates both arms rather than one, because a phase is only
    complete when every arm of it is.
    """

    flat = root / "sequence_results.json"
    if flat.is_file():
        return (flat,)
    return tuple(
        candidate
        for label in PAIRED_PERSISTENCE_VARIANTS
        if (candidate := root / label / "sequence_results.json").is_file()
    )


def require_complete_phase(root: Path, *, phase_name: str = "execution") -> Sequence[Mapping[str, object]]:
    """Fail closed unless every phase episode reports complete model usage.

    Returns the accepted payloads so a caller can assert on them; the check itself
    is the side effect of calling this.
    """

    results_paths = _result_paths(root)
    if not results_paths:
        raise RuntimeError(
            f"{phase_name} phase has no readable sequence results under {root}"
        )
    payloads: list[Mapping[str, object]] = []
    for results_path in results_paths:
        try:
            payload = json.loads(results_path.read_text(encoding="utf-8"))
            episodes = payload["episodes"]
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise RuntimeError(f"{phase_name} phase has no readable sequence results") from exc
        if not isinstance(episodes, list) or not episodes:
            raise RuntimeError(f"{phase_name} phase has no episodes")
        rejected = []
        for episode in episodes:
            usage = episode.get("token_usage") if isinstance(episode, Mapping) else None
            if not isinstance(usage, Mapping) or usage.get("model_usage_complete") is not True:
                rejected.append(
                    str(episode.get("task_id", "unknown"))
                    if isinstance(episode, Mapping)
                    else "unknown"
                )
        if rejected:
            raise RuntimeError(
                f"{phase_name} infrastructure failure: incomplete model usage for "
                + ", ".join(rejected)
            )
        payloads.append(payload)
    return tuple(payloads)


__all__ = ["PAIRED_PERSISTENCE_VARIANTS", "require_complete_phase"]
