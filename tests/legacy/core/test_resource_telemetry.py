"""The resource_telemetry producer: honest totals, and refusal when partial.

The channel's whole point is that a cost-aware method can trust what it is handed.
Two rules do the work, and most of these tests exist to pin them: ``None`` means
*not measured* (never zero), and a **partial** sum is never published under a
total's name.
"""

from __future__ import annotations

import json

import pytest

from rsimem.lifecycle import RawResourceUsage
from rsimem.memory.operation_graph import (
    ArtifactKind,
    ArtifactNode,
    AtomicOperationRecorder,
    AppendOnlyOperationEvidenceLog,
    OperationContext,
    OperationGraph,
    OperationKind,
    OperationRecord,
    OperationSpec,
    OperationStatus,
    build_artifact_id,
    build_operation_id,
    materialize_operation_graph,
)
from rsimem.memory.resource_telemetry import (
    COUNTER_USAGE_FIELDS,
    LATENCY_FIELD,
    OPTIONAL_USAGE_FIELDS,
    RESOURCE_METRICS,
    ResourceMetric,
    ResourceTelemetry,
    ResourceTelemetrySample,
    ResourceTelemetryStarved,
    build_resource_telemetry,
    samples_for_episode,
)

_CONTEXT = OperationContext(
    run_id="run.telemetry",
    episode_id="episode.telemetry",
    session_id="session.telemetry",
    task_id="task.telemetry",
    policy_version="policy.telemetry",
    prompt_version="prompt.telemetry",
    framework_version="framework.telemetry",
)


def _record(
    *,
    step: str,
    latency_ms: int,
    usage: RawResourceUsage = RawResourceUsage(),
    episode_id: str = "episode.telemetry",
    status: OperationStatus = OperationStatus.SUCCESS,
) -> OperationRecord:
    context = _CONTEXT if episode_id == "episode.telemetry" else OperationContext(
        run_id=_CONTEXT.run_id, episode_id=episode_id, session_id=_CONTEXT.session_id,
        task_id=_CONTEXT.task_id, policy_version=_CONTEXT.policy_version,
        prompt_version=_CONTEXT.prompt_version, framework_version=_CONTEXT.framework_version,
    )
    return OperationRecord(
        operation_id=build_operation_id(OperationKind.FACT_EXTRACTION, context, step_id=step),
        kind=OperationKind.FACT_EXTRACTION,
        context=context,
        parent_operation_ids=(),
        input_artifact_ids=(),
        output_artifact_ids=(),
        retry_identity="attempt-0",
        status=status,
        reason_code=None if status is OperationStatus.SUCCESS else "extraction_failed",
        latency_ms=latency_ms,
        usage=usage,
    )


def _telemetry(*records: OperationRecord) -> ResourceTelemetry:
    return build_resource_telemetry(OperationGraph((), tuple(records), ()))


# -- the vocabulary cannot drift from RawResourceUsage -------------------------


def test_the_vocabulary_is_exactly_raw_resource_usage_plus_latency() -> None:
    declared = set(RawResourceUsage.__dataclass_fields__) - {"schema_version"}
    assert declared == set(OPTIONAL_USAGE_FIELDS) | set(COUNTER_USAGE_FIELDS)
    assert set(RESOURCE_METRICS) == declared | {LATENCY_FIELD}


# -- None is not zero ---------------------------------------------------------


def test_an_unmeasured_family_stays_none_rather_than_zero() -> None:
    telemetry = _telemetry(_record(step="a", latency_ms=12))
    assert telemetry.total("input_tokens") is None
    assert telemetry.total("output_tokens") is None
    # The recorder times the scope itself, so wall time is always there.
    assert telemetry.total(LATENCY_FIELD) == 12


def test_a_zero_that_was_measured_is_reported_as_zero() -> None:
    telemetry = _telemetry(
        _record(step="a", latency_ms=12, usage=RawResourceUsage(input_tokens=0))
    )
    assert telemetry.total("input_tokens") == 0
    assert telemetry.coverage("input_tokens") == (1, 1)


def test_counters_are_measured_by_contract_and_sum() -> None:
    telemetry = _telemetry(
        _record(step="a", latency_ms=1, usage=RawResourceUsage(model_requests=2)),
        _record(step="b", latency_ms=2, usage=RawResourceUsage(model_requests=3)),
    )
    assert telemetry.total("model_requests") == 5
    assert telemetry.coverage("model_requests") == (2, 2)


# -- a partial total is refused, not published ---------------------------------


def test_a_partial_token_total_is_none_and_coverage_tells_the_truth() -> None:
    telemetry = _telemetry(
        _record(step="a", latency_ms=1, usage=RawResourceUsage(input_tokens=10)),
        _record(step="b", latency_ms=1),  # provider usage never supplied
    )
    assert telemetry.total("input_tokens") is None
    assert telemetry.coverage("input_tokens") == (1, 2)
    assert telemetry.values("input_tokens") == (10,)


def test_the_payload_distinguishes_partial_from_complete() -> None:
    telemetry = _telemetry(
        _record(step="a", latency_ms=1, usage=RawResourceUsage(input_tokens=10)),
        _record(step="b", latency_ms=1),
    )
    payload = telemetry.to_payload()
    assert payload["totals"]["input_tokens"] is None
    assert payload["coverage"]["input_tokens"] == 1
    assert payload["totals"][LATENCY_FIELD] == 2
    assert json.loads(json.dumps(payload)) == payload


# -- fail-closed requirements --------------------------------------------------


def test_an_empty_producer_is_starved_for_every_family() -> None:
    with pytest.raises(ResourceTelemetryStarved) as excinfo:
        _telemetry().require({ResourceMetric.WALL_TIME})
    assert excinfo.value.missing == (ResourceMetric.WALL_TIME.value,)
    assert "no resource samples" in str(excinfo.value)


def test_wall_time_is_satisfiable_on_an_unwired_run() -> None:
    telemetry = _telemetry(_record(step="a", latency_ms=7))
    assert telemetry.require({ResourceMetric.WALL_TIME}) is telemetry


def test_tokens_are_starved_when_the_provider_never_reported_them() -> None:
    """The live bridge path supplies no usage, so this is the realistic case."""

    with pytest.raises(ResourceTelemetryStarved) as excinfo:
        _telemetry(_record(step="a", latency_ms=7)).require({ResourceMetric.TOKENS})
    assert excinfo.value.missing == (ResourceMetric.TOKENS.value,)


def test_a_partially_measured_family_is_starved_not_rounded() -> None:
    telemetry = _telemetry(
        _record(step="a", latency_ms=1, usage=RawResourceUsage(input_tokens=10)),
        _record(step="b", latency_ms=1),
    )
    with pytest.raises(ResourceTelemetryStarved) as excinfo:
        telemetry.require({ResourceMetric.TOKENS})
    assert excinfo.value.missing == (ResourceMetric.TOKENS.value,)
    assert "part of the run" in str(excinfo.value)


def test_requiring_nothing_never_raises() -> None:
    assert _telemetry().require(()) is not None


def test_a_counter_family_is_measured_by_contract() -> None:
    """Counters are typed ``int`` with a ``0`` default, so they have no partial case."""

    telemetry = _telemetry(
        _record(step="a", latency_ms=1, usage=RawResourceUsage(model_requests=1)),
        _record(step="b", latency_ms=1, usage=RawResourceUsage(model_requests=1)),
    )
    assert telemetry.require({ResourceMetric.PROVIDER_CALLS}) is telemetry
    # Even a record that supplied no usage at all counts as "zero requests".
    assert _telemetry(_record(step="c", latency_ms=1)).require(
        {ResourceMetric.PROVIDER_CALLS}
    ).total("model_requests") == 0


# -- the producer reads the graph the run already records ----------------------


def test_the_producer_reads_a_real_recorded_graph() -> None:
    context = _CONTEXT
    log = AppendOnlyOperationEvidenceLog()
    recorder = AtomicOperationRecorder(log)
    artifact = ArtifactNode(
        artifact_id=build_artifact_id(
            ArtifactKind.EXTRACTED_FACT, context, logical_name="fact",
            content_digest="0" * 64,
        ),
        kind=ArtifactKind.EXTRACTED_FACT,
        artifact_schema_version="artifact-v1",
        content_digest="0" * 64,
        byte_size=1,
        token_size=1,
        revision=None,
        provenance_ref="prov.fact",
    )
    recorder.record_artifact(artifact)
    spec = OperationSpec(
        build_operation_id(OperationKind.FACT_EXTRACTION, context, step_id="extract"),
        OperationKind.FACT_EXTRACTION,
        context,
        (),
        (),
        "attempt-0",
    )
    with recorder.operation_scope(spec) as operation:
        operation.complete(output_artifact_ids=(artifact.artifact_id,))
    telemetry = build_resource_telemetry(materialize_operation_graph(log.events))
    assert telemetry.sample_count == 1
    sample = telemetry.samples[0]
    assert sample.kind == OperationKind.FACT_EXTRACTION.value
    assert sample.episode_id == context.episode_id
    assert sample.status == OperationStatus.SUCCESS.value
    # A real recorded scope has real wall time; nothing else was supplied.
    assert sample.latency_ms >= 0
    assert telemetry.total("input_tokens") is None


def test_samples_can_be_selected_per_episode() -> None:
    telemetry = _telemetry(
        _record(step="a", latency_ms=1),
        _record(step="b", latency_ms=2, episode_id="episode.other"),
    )
    assert len(samples_for_episode(telemetry, "episode.telemetry")) == 1
    assert len(samples_for_episode(telemetry, "episode.other")) == 1
    assert samples_for_episode(telemetry, "episode.absent") == ()


# -- shape and content safety --------------------------------------------------


def test_payload_round_trips_and_refuses_undeclared_fields() -> None:
    telemetry = _telemetry(
        _record(step="a", latency_ms=1, usage=RawResourceUsage(input_tokens=4))
    )
    payload = telemetry.to_payload()
    assert ResourceTelemetry.from_payload(payload).to_payload() == payload
    with pytest.raises(ValueError):
        ResourceTelemetry.from_payload({**payload, "transcript": "leaked"})
    sample = telemetry.samples[0].to_payload()
    with pytest.raises(ValueError):
        ResourceTelemetrySample.from_payload({**sample, "memory_content": "leaked"})


def test_a_sample_refuses_a_negative_latency() -> None:
    with pytest.raises(ValueError):
        ResourceTelemetrySample(
            operation_id="op.x", kind="fact_extraction", episode_id="e",
            policy_version="p", status="success", latency_ms=-1,
            usage=RawResourceUsage(),
        )


def test_an_unknown_field_is_refused_rather_than_defaulted() -> None:
    telemetry = _telemetry(_record(step="a", latency_ms=1))
    with pytest.raises(ValueError):
        telemetry.total("wall_seconds")
    with pytest.raises(ValueError):
        telemetry.coverage("not_a_field")


def test_the_producer_refuses_a_foreign_graph_object() -> None:
    with pytest.raises(TypeError):
        build_resource_telemetry({"not": "a graph"})  # type: ignore[arg-type]


# -- the live snapshot ---------------------------------------------------------


def test_the_snapshot_round_trips_and_is_replaced_not_appended(tmp_path) -> None:
    from rsimem.memory.resource_telemetry import JsonResourceTelemetrySnapshot

    snapshot = JsonResourceTelemetrySnapshot(tmp_path / "rsimem_resource_telemetry.jsonl")
    assert snapshot.read().is_empty  # absent file reads as empty, not as an error
    first = _telemetry(_record(step="a", latency_ms=3))
    snapshot.write(first)
    assert snapshot.read().to_payload() == first.to_payload()
    second = _telemetry(_record(step="a", latency_ms=3), _record(step="b", latency_ms=4))
    snapshot.write(second)
    assert snapshot.read().sample_count == 2
    assert len(snapshot.path.read_text(encoding="utf-8").splitlines()) == 1


def test_the_snapshot_refuses_a_symlinked_path(tmp_path) -> None:
    from rsimem.memory.resource_telemetry import JsonResourceTelemetrySnapshot

    target = tmp_path / "target.jsonl"
    target.write_text("", encoding="utf-8")
    link = tmp_path / "link.jsonl"
    link.symlink_to(target)
    with pytest.raises(ValueError):
        JsonResourceTelemetrySnapshot(link).read()


def test_the_snapshot_refuses_a_multi_record_file(tmp_path) -> None:
    from rsimem.memory.resource_telemetry import JsonResourceTelemetrySnapshot

    path = tmp_path / "rsimem_resource_telemetry.jsonl"
    path.write_text('{"schema_version": 1}\n{"schema_version": 1}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="exactly one record"):
        JsonResourceTelemetrySnapshot(path).read()
