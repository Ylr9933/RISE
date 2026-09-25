"""The provenance file is additive: it cannot perturb any existing channel.

``rsimem_provenance_joins.jsonl`` is written next to the other evidence planes,
which is also the directory ``adamem_launcher._trace_paths`` collects traces
from -- it globs ``*.jsonl`` and only excludes ``artifacts/`` directories and
``ledger.jsonl`` by name.  So the provenance file *is* handed to the AdaMem
feedback builder whether or not a channel wants it.

These tests pin the two halves of that situation:

* it must not perturb the channels that already exist (the trajectory and
  outcome payloads stay byte-identical, so no historical ``request_digest``
  moves because instrumentation became richer);
* it must not be silently accepted as provenance either -- until the builder
  reads the file by name, declaring ``provenance_joins`` stays information
  starvation and fails closed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from experiments.adamem.adamem_launcher import _trace_paths
from experiments.adamem.adamem_runtime import build_pure_process_feedback
from rsimem.memory_systems.adamem.adapter import AdaMemFeedbackView

_TRACE = (
    '{"type":"message","message":{"role":"user","content":[{"type":"text","text":"hello"}]}}\n'
    '{"type":"message","message":{"role":"assistant","content":[{"type":"text","text":"visible"}]}}\n'
    '{"type":"runtime_request","payload":{"name":"memory"}}\n'
    '{"type":"grading_result","task_id":"t","passed":true}\n'
)

_PROVENANCE_RECORDS = (
    '{"record":"edge","payload":{"schema_version":1,"edge_id":"provenance-edge.'
    + "0" * 40
    + '","kind":"write_time","parent_id":"artifact.source.v1",'
    '"child_id":"artifact.fact.v1","parent_kind":"source_observation",'
    '"child_kind":"extracted_fact","operation_id":"op.extract.v1",'
    '"policy_version":"static-writeback-v1","status":"success","reason_code":null}}\n'
    '{"record":"outcome","payload":{"schema_version":1,"outcome_id":"provenance-outcome.'
    + "1" * 40
    + '","operation_id":"op.outcome.v1","kind":"task_completion","success":true,'
    '"evidence_id":"memory-use-evidence.' + "2" * 40 + '"}}\n'
)


def _evidence_dir(tmp_path: Path, *, with_provenance: bool) -> tuple[Path, ...]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    trace = tmp_path / "rsimem_memory_events.jsonl"
    trace.write_text(_TRACE, encoding="utf-8")
    paths = [trace]
    if with_provenance:
        provenance = tmp_path / "rsimem_provenance_joins.jsonl"
        provenance.write_text(_PROVENANCE_RECORDS, encoding="utf-8")
        paths.append(provenance)
    return tuple(sorted(paths))


def test_trace_collection_picks_up_the_provenance_file(tmp_path: Path) -> None:
    paths = _evidence_dir(tmp_path, with_provenance=True)
    collected = _trace_paths(tmp_path)
    assert {path.name for path in collected} == {path.name for path in paths}
    assert "rsimem_provenance_joins.jsonl" in {path.name for path in collected}


def test_provenance_records_are_not_trace_events(tmp_path: Path) -> None:
    """The provenance file carries no ``type``, so the trace parser skips it."""

    for line in _PROVENANCE_RECORDS.splitlines():
        assert "type" not in json.loads(line)


def test_trajectory_channel_is_byte_identical_with_and_without_provenance(
    tmp_path: Path,
) -> None:
    without = build_pure_process_feedback(
        feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY,
        trace_paths=_evidence_dir(tmp_path / "a", with_provenance=False),
    )
    with_provenance = build_pure_process_feedback(
        feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY,
        trace_paths=_evidence_dir(tmp_path / "b", with_provenance=True),
    )
    assert json.dumps(without, sort_keys=True) == json.dumps(
        with_provenance, sort_keys=True
    )


def test_outcome_channel_is_byte_identical_with_and_without_provenance(
    tmp_path: Path,
) -> None:
    without = build_pure_process_feedback(
        feedback_view=AdaMemFeedbackView.OUTCOME_ONLY,
        trace_paths=_evidence_dir(tmp_path / "a", with_provenance=False),
    )
    with_provenance = build_pure_process_feedback(
        feedback_view=AdaMemFeedbackView.OUTCOME_ONLY,
        trace_paths=_evidence_dir(tmp_path / "b", with_provenance=True),
    )
    assert without == with_provenance
    assert without["terminal_outcome"]["passed_count"] == 1


def test_declaring_provenance_still_fails_closed(tmp_path: Path) -> None:
    """The file existing is not the same as the channel being supported."""

    paths = _evidence_dir(tmp_path, with_provenance=True)
    with pytest.raises(ValueError, match="cannot supply"):
        build_pure_process_feedback(
            feedback_view=AdaMemFeedbackView.CUSTOM,
            trace_paths=paths,
            channels={"provenance_joins"},
        )


def test_the_resource_snapshot_does_not_perturb_the_outcome_channel(
    tmp_path: Path,
) -> None:
    """The telemetry file lands in the same globbed directory; it must stay inert."""

    telemetry = tmp_path / "b" / "rsimem_resource_telemetry.jsonl"
    telemetry.parent.mkdir(parents=True, exist_ok=True)
    telemetry.write_text(
        '{"coverage":{"latency_ms":1},"record":"resource_telemetry",'
        '"sample_count":1,"samples":[],"schema_version":1,"totals":{"latency_ms":3}}\n',
        encoding="utf-8",
    )
    without = build_pure_process_feedback(
        feedback_view=AdaMemFeedbackView.OUTCOME_ONLY,
        trace_paths=_evidence_dir(tmp_path / "a", with_provenance=False),
    )
    with_telemetry = build_pure_process_feedback(
        feedback_view=AdaMemFeedbackView.OUTCOME_ONLY,
        trace_paths=(
            *_evidence_dir(tmp_path / "b", with_provenance=False),
            telemetry,
        ),
    )
    assert without == with_telemetry
    assert "type" not in json.loads(telemetry.read_text(encoding="utf-8"))
