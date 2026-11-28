"""Run one isolated B0/B2 AdaMem trajectory through vendored PAST-Bench."""

from __future__ import annotations

from experiments.campaign_model import CAMPAIGN_MODEL_ID

import argparse
import hashlib
import json
import os
import subprocess
import time
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Mapping

import yaml

from rsimem.evaluation.acceptance import require_complete_phase
from rsimem.hosts.hermes.runtime import build_past_environment

from rsimem.memory_systems.adamem.adapter import (
    AdaMemFeedbackView,
    AdaMemPolicy,
    bind_to_static_writeback,
    resolve_feedback_channels,
    update_policy,
)
from rsimem.memory_systems.adamem.native_policy import bind_to_hermes_native
from rsimem.memory.surface_policy import RuntimeSurfacePolicy
from .adamem_experiment import AdaMemCondition, AdaMemRunSpec, feedback_view_for_condition
from .adamem_runtime import (
    AdaMemPolicyReceipt,
    _channel_digest,
    build_pure_process_feedback,
    materialize_phase_manifest,
    materialize_static_manifest,
    split_family_manifest,
)


FROZEN_MODEL_ID = CAMPAIGN_MODEL_ID


_past_environment = build_past_environment


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=True, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"unreadable JSON artifact: {path}") from exc


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _observed_code_revision(repo_root: Path | None = None) -> dict[str, object]:
    """Read the live source revision at run start for provenance validation."""

    root = (repo_root or Path.cwd()).expanduser().resolve()

    def git(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", *args], cwd=root, check=True, capture_output=True,
                text=True,
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return ""

    return {
        "git_revision": git("rev-parse", "HEAD"),
        "working_tree": "clean" if git("status", "--porcelain=v1") == "" else "dirty",
    }


def _parse_feedback_channels(raw: str | None) -> tuple[str, ...] | None:
    if raw is None:
        return None
    values = tuple(item.strip() for item in raw.split(",") if item.strip())
    if len(values) != len(set(values)):
        raise ValueError("--feedback-channels must not contain duplicates")
    return values


def _read_yaml(path: Path) -> dict[str, object]:
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("AdaMem source sequence must be a mapping")
    return value


def _trace_paths(root: Path) -> list[Path]:
    return sorted(
        path for path in root.rglob("*.jsonl")
        if path.parent.name != "artifacts" and path.name != "ledger.jsonl"
    )


def _declared_persistence_surfaces(source: Mapping[str, object]) -> tuple[tuple[str, ...], bool]:
    """Benchmark-declared persistence surfaces for a family, as a pure label.

    ``expected_persistence_signal`` describes *how the task was designed*, not
    what the method under test is capable of.  It is recorded so that outcomes
    can be attributed after the fact, and it must never decide whether an
    update may be attempted: RSIMem narrows what a method can *see*, never what
    it is allowed to *do*.  Any inapplicability a method reports has to come
    from its own capability registry instead.

    For the same reason this never raises on a missing or partial declaration:
    letting benchmark metadata abort a run would be just another output-side
    gate.  Completeness is reported alongside the values instead.

    Returns the sorted declared surfaces and whether every episode declared one.
    """
    episodes = source.get("episodes")
    if not isinstance(episodes, list) or not episodes:
        raise ValueError("AdaMem source sequence requires episodes")
    declared = [
        item.get("expected_persistence_signal")
        for item in episodes if isinstance(item, Mapping)
    ]
    complete = bool(declared) and all(
        isinstance(signal, str) and signal for signal in declared
    )
    return tuple(sorted({signal for signal in declared if isinstance(signal, str) and signal})), complete


def _require_accepted_phase(root: Path) -> None:
    require_complete_phase(root, phase_name="AdaMem")


def compare_run_manifests(left_path: Path, right_path: Path) -> dict[str, tuple[object, object]]:
    """Return only permitted B0/B2 identity differences or fail closed."""
    try:
        left = json.loads(left_path.read_text(encoding="utf-8"))
        right = json.loads(right_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("AdaMem run manifest cannot be read") from exc
    if not isinstance(left, dict) or not isinstance(right, dict) or set(left) != set(right):
        raise ValueError("AdaMem run manifest shape differs")
    allowed = {
        "run_id", "condition", "feedback_view", "port_offset", "split_id",
        "state_directory", "trace_directory", "artifact_directory", "mem0_collection",
        "feedback_channels", "feedback_channel_digest",
    }
    differences = {
        key: (left[key], right[key]) for key in left if left[key] != right[key]
    }
    unexpected = set(differences) - allowed
    if unexpected:
        raise ValueError(
            "AdaMem run identity drift: " + ", ".join(sorted(unexpected))
        )
    return differences


#: How many times the updater call is sent before the run is allowed to fail.  Each
#: attempt is a fresh request, so a retry costs only the time it takes to fail.
UPDATER_ATTEMPTS = 4

#: Statuses a second identical request can plausibly satisfy.  A gateway 400 is
#: included because it was measured to be transient on this route: the exact request
#: that returned 400 answered 200 when resent unchanged, and no body differed.
_TRANSIENT_UPDATER_STATUS = frozenset({400, 408, 409, 425, 429, 500, 502, 503, 504})


def _is_transient_updater_failure(error: BaseException) -> bool:
    """Whether resending the same updater request could succeed.

    Deliberately not "retry everything": a 401, a wrong model name, or a malformed
    response are deterministic, and retrying them turns a clear configuration error
    into a slow one.  The split is between "the request was rejected" (retry) and
    "this request is not acceptable" (do not).
    """

    if isinstance(error, urllib.error.HTTPError):
        return error.code in _TRANSIENT_UPDATER_STATUS
    # Timeouts, DNS failures and resets raise URLError or OSError without an HTTP
    # status; none of them says the request itself was wrong.
    return isinstance(error, (urllib.error.URLError, TimeoutError, OSError))


def _updater_failure_detail(error: urllib.error.HTTPError) -> str:
    """The provider's own words, which the status line alone does not carry.

    Without this the run recorded ``HTTP Error 400: Bad Request`` and nothing else,
    which is why a transient gateway rejection and a genuinely malformed request
    looked identical -- and why establishing which one it was needed a manual replay.
    """

    try:
        body = error.read().decode("utf-8", errors="replace").strip()
    except Exception:  # pragma: no cover - a body that cannot be read is not fatal
        return ""
    return body[:400]


def _post_updater_request(
    body: Mapping[str, object], *, api_key: str, base_url: str, model: str,
) -> dict[str, object]:
    """Send the updater request, retrying only failures a resend could fix."""

    endpoint = base_url.rstrip("/") + "/chat/completions"
    encoded = json.dumps(body, ensure_ascii=True).encode("utf-8")
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    last_error: BaseException | None = None
    for attempt in range(1, UPDATER_ATTEMPTS + 1):
        transport = urllib.request.Request(
            endpoint, data=encoded, headers=headers, method="POST",
        )
        try:
            with urllib.request.urlopen(transport, timeout=90) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            if not _is_transient_updater_failure(error):
                raise
            last_error = error
            detail = _updater_failure_detail(error)
            print(
                f"[updater] attempt {attempt}/{UPDATER_ATTEMPTS} rejected with "
                f"HTTP {error.code}"
                + (f": {detail}" if detail else "")
                + ("; retrying" if attempt < UPDATER_ATTEMPTS else "; giving up"),
                flush=True,
            )
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            if not _is_transient_updater_failure(error):
                raise
            last_error = error
            print(
                f"[updater] attempt {attempt}/{UPDATER_ATTEMPTS} failed: "
                f"{type(error).__name__}: {error}"
                + ("; retrying" if attempt < UPDATER_ATTEMPTS else "; giving up"),
                flush=True,
            )
        else:
            if attempt > 1:
                print(f"[updater] attempt {attempt} succeeded", flush=True)
            if not isinstance(payload, dict):
                raise ValueError("AdaMem reflection response is not an object")
            return payload
        # The failure is cheap; the paid prefix it would otherwise discard is not.
        time.sleep(min(2 ** (attempt - 1), 8))
    raise RuntimeError(
        f"AdaMem updater failed after {UPDATER_ATTEMPTS} attempts: "
        f"{type(last_error).__name__}: {last_error}"
    ) from last_error


def _reflect_via_openai(
    request: Mapping[str, object], *, api_key: str, base_url: str, model: str,
    max_tokens: int, temperature: float,
) -> tuple[str, dict[str, int | None]]:
    body = {
        "model": model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You update an AdaMem policy. Return only one JSON object using "
                    "optional fields general_policy, set, and remove. Make a reusable "
                    "policy change only when the deployment-visible feedback supports it; "
                    "otherwise return {}. Do not add task answers or benchmark-specific facts."
                ),
            },
            {"role": "user", "content": json.dumps(request, ensure_ascii=True, sort_keys=True)},
        ],
    }
    payload = _post_updater_request(
        body, api_key=api_key, base_url=base_url, model=model,
    )
    choices = payload.get("choices") if isinstance(payload, dict) else None
    if not isinstance(choices, list) or len(choices) != 1:
        raise ValueError("AdaMem reflection response has no unique choice")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise ValueError("AdaMem reflection response has no text content")
    usage = payload.get("usage") if isinstance(payload, dict) else None
    if not isinstance(usage, Mapping):
        raise ValueError("AdaMem reflection response lacks usage")

    def integer(*names: str, required: bool = False) -> int | None:
        for name in names:
            value = usage.get(name)
            if type(value) is int and value >= 0:
                return value
        if required:
            raise ValueError("AdaMem reflection usage is incomplete")
        return None

    normalized_usage = {
        "input_tokens": integer("prompt_tokens", "input_tokens", required=True),
        "output_tokens": integer("completion_tokens", "output_tokens", required=True),
        "total_tokens": integer("total_tokens"),
        "cache_read_tokens": integer("prompt_cache_hit_tokens", "cache_read_tokens"),
        "cache_write_tokens": integer("cache_creation_input_tokens", "cache_write_tokens"),
        "reasoning_tokens": integer("reasoning_tokens"),
        "request_count": 1,
        "usage_complete": True,
    }
    return content, normalized_usage


def _past_command(
    *, past_bin: Path, past_root: Path, sequence: Path, trace_dir: Path,
    config: Path, registry: Path, model: str, api_key: str | None, base_url: str,
    policy_path: Path | None,
    port_offset: int, state_dir: Path | None = None, hermes_home_dir: Path | None = None,
    artifact_dir: Path | None = None,
    native_hermes: bool = False,
    native_policy_path: Path | None = None,
) -> list[str]:
    if not api_key:
        raise ValueError("PAST-Bench run requires an explicit API key")
    command = [
        str(past_bin), "evolve", "--sequence", str(sequence), "--agent", "hermes",
        "--runtime", "local", "--sandbox", "--sandbox-tools", "--no-judge",
        "--compare-no-persistence", "--config", str(config),
        "--registry", str(registry), "--trace-dir", str(trace_dir), "--model", model,
        "--api-key", api_key, "--base-url", base_url, "--rsimem-mode", "native+ledger",
        "--rsimem-semantic-writeback-mode",
        "disabled" if native_hermes else "static",
        "--port-offset", str(port_offset),
    ]
    if policy_path is not None:
        command.extend([
            "--rsimem-hermes-adamem-policy" if native_hermes else "--rsimem-adamem-policy",
            str(policy_path),
        ])
    isolated = (state_dir, hermes_home_dir, artifact_dir)
    if any(value is not None for value in isolated):
        if any(value is None for value in isolated):
            raise ValueError("AdaMem phase isolation requires state, home, and artifact paths")
        command.extend([
            "--rsimem-state-dir", str(state_dir),
            "--rsimem-hermes-home-dir", str(hermes_home_dir),
            "--rsimem-artifact-dir", str(artifact_dir),
        ])
    return command


def run_trajectory(
    *, source_sequence: Path, run: AdaMemRunSpec, condition: AdaMemCondition,
    cutover_label: str, output_root: Path, past_bin: Path, past_root: Path,
    config: Path, registry: Path, base_model: str, meta_agent_model: str,
    base_url: str, api_key: str | None, update_budget: int, temperature: float,
    port_offset: int = 1000, dry_run: bool = False,
    condition_label: str | None = None,
    code_revision: Mapping[str, object] | None = None,
    observed_code_revision: Mapping[str, object] | None = None,
    native_hermes: bool = False,
    feedback_channels: tuple[str, ...] | None = None,
    suffix_policy: str = "updated",
    borrow_trajectory: Path | None = None,
    prefix_only: bool = False,
) -> AdaMemPolicyReceipt:
    """Execute prefix/update/suffix with a policy state transition at the cutover."""

    if suffix_policy not in {"updated", "root"}:
        raise ValueError("AdaMem suffix policy must be 'updated' or 'root'")
    if prefix_only and borrow_trajectory is not None:
        raise ValueError("a borrowing run produces no prefix to stop after")
    if update_budget != 1:
        raise ValueError("AdaMem baseline currently permits exactly one update")
    if not isinstance(base_model, str) or not base_model.strip():
        raise ValueError("AdaMem trajectory requires a non-empty base model")
    if not isinstance(meta_agent_model, str) or not meta_agent_model.strip():
        raise ValueError("AdaMem trajectory requires a non-empty meta-agent model")
    if base_model != meta_agent_model:
        raise ValueError("AdaMem trajectory requires matching base/meta models")
    source = _read_yaml(source_sequence)
    episodes = source.get("episodes")
    if not isinstance(episodes, list):
        raise ValueError("AdaMem source sequence requires episodes")
    # Temporary phase manifests live under the run artifact root, so retain
    # the original sequence directory as the authority for relative task refs.
    for episode in episodes:
        if not isinstance(episode, dict) or not isinstance(episode.get("task"), str):
            raise ValueError("AdaMem source episode task is invalid")
        task = Path(episode["task"])
        if not task.is_absolute():
            episode["task"] = str((source_sequence.parent / task).resolve())
    cutover_index = next(
        (index for index, item in enumerate(episodes)
         if isinstance(item, dict) and item.get("label") == cutover_label),
        None,
    )
    post_cutover = episodes[cutover_index + 1:] if cutover_index is not None else []
    has_post_update_learning = any(item.get("bucket") == "learn" for item in post_cutover)
    declared_surfaces, declared_surfaces_complete = _declared_persistence_surfaces(source)
    split = split_family_manifest(
        source, cutover_label=cutover_label,
        require_post_update_learning=(
            condition is not AdaMemCondition.MEM0_STATIC and has_post_update_learning
        ),
    )
    if split.family_id not in source_sequence.name:
        # The source filename is audit metadata, never a replacement for YAML identity.
        pass
    run_root = output_root / run.run_id
    prefix_root = run_root / "prefix"
    suffix_root = run_root / "suffix"
    policy_root = AdaMemPolicy.root()
    configured_channels = (
        tuple(sorted(resolve_feedback_channels(
            feedback_view=AdaMemFeedbackView.CUSTOM,
            channels=feedback_channels,
        )))
        if feedback_channels is not None else None
    )
    declared_view = feedback_view_for_condition(condition)
    effective_view = (
        AdaMemFeedbackView.CUSTOM if configured_channels is not None else declared_view
    )
    selected_channels = (
        configured_channels
        if configured_channels is not None
        else tuple(sorted(resolve_feedback_channels(feedback_view=declared_view)))
        if declared_view is not None else ()
    )
    observed_revision = dict(observed_code_revision or _observed_code_revision())
    root_file = run_root / "policies" / "policy_root.json"
    _write_json(root_file, policy_root.payload())
    _write_json(run_root / "trajectory_split.json", split.payload())
    _write_json(run_root / "run_manifest.json", {
        "schema": "rsimem-adamem-run-manifest-v1",
        "protocol_id": "adamem-trajectory-baseline-v1",
        "run_id": run.run_id,
        "condition": condition_label or condition.value,
        "feedback_view": effective_view.value if effective_view is not None else None,
        "feedback_channels": list(selected_channels),
        "feedback_channel_digest": _channel_digest(selected_channels),
        "source_sequence_digest": _file_digest(source_sequence),
        "split_id": split.split_id,
        "base_model": base_model,
        "meta_agent_model": meta_agent_model,
        "temperature": temperature,
        "update_budget": update_budget,
        "policy_update_space": "versioned_semantic_extraction_policy_only",
        "mem0_backend": "hermes-native-semantic-v1" if native_hermes else "static-writeback-hermes-v1",
        "method_id": "hermes-native" if native_hermes else "static-writeback",
        "declared_persistence_surfaces": list(declared_surfaces),
        "declared_persistence_surfaces_complete": declared_surfaces_complete,
        "declared_surface_is_semantic_only": declared_surfaces == ("memory",),
        "output_decision_gate": "none",
        "surface_policy": RuntimeSurfacePolicy.from_hermes_flags(
            memory_enabled=True,
            user_profile_enabled=True,
            skills_enabled=True,
            session_search_enabled=True,
            policy_id="mem0-semantic-v1",
        ).payload(),
        "past_bin_digest": _file_digest(past_bin),
        "config_digest": _file_digest(config),
        "registry_digest": _file_digest(registry),
        "port_offset": port_offset,
        "replicate": run.replicate,
        "code_revision": dict(code_revision or {}),
        "observed_code_revision": observed_revision,
        "state_directory": run.state_directory,
        "trace_directory": run.trace_directory,
        "artifact_directory": run.artifact_directory,
        "mem0_collection": run.mem0_collection,
    })

    if condition is AdaMemCondition.MEM0_STATIC:
        # B0 has no update boundary.  Preserve the family's original history
        # anchors by executing its complete sequence in one PAST process.
        static_manifest_file = run_root / "manifests" / "static.yaml"
        static_manifest_file.parent.mkdir(parents=True, exist_ok=True)
        static_manifest_file.write_text(
            yaml.safe_dump(materialize_static_manifest(source), sort_keys=False),
            encoding="utf-8",
        )
        if not dry_run:
            environment = _past_environment(
                base_url=base_url, api_key=api_key, auxiliary_model=meta_agent_model,
            )
            subprocess.run(
                _past_command(
                    past_bin=past_bin, past_root=past_root, sequence=static_manifest_file,
                    trace_dir=run_root / "static", config=config, registry=registry,
                    model=base_model, api_key=api_key, base_url=base_url, policy_path=None,
                    port_offset=port_offset,
                    state_dir=run_root / run.state_directory / "static",
                    hermes_home_dir=run_root / "hermes_home" / "static",
                    artifact_dir=run_root / run.artifact_directory / "static",
                    native_hermes=native_hermes,
                ), cwd=past_root, check=True, env=environment,
            )
            _require_accepted_phase(run_root / "static")
        receipt = AdaMemPolicyReceipt.static(
            split=split, policy=policy_root, feedback_channels=selected_channels,
        )
        _write_json(run_root / "policy_receipt.json", receipt.payload())
        return receipt

    # A borrowed trajectory supplies the prefix state and the policy artifact instead of
    # this run producing its own.  It exists because extraction and the update are both
    # LLM calls: two runs given identical inputs still write different facts, so "two arms
    # differing only in the suffix policy" holds for the configuration and not for the
    # prefix they consume (docs/archive/legacy/agent_coordination.md R30).  Pointing both arms at one
    # frozen trajectory makes the prefix byte-identical and leaves the suffix policy as
    # the only difference.
    #
    # PAST copies only ``memories/``, ``skills/`` and ``sessions/`` out of the fixture
    # directory, so a prefix home is exactly the durable state a suffix is meant to
    # inherit -- not the episodes that produced it.
    borrowed = None
    if borrow_trajectory is not None:
        borrowed = borrow_trajectory.expanduser().resolve()
        borrowed_home = borrowed / "hermes_home" / "prefix"
        borrowed_policy = borrowed / "policies" / "policy_active.json"
        borrowed_prefix = borrowed / "prefix"
        for label, path in (
            ("hermes home", borrowed_home),
            ("active policy", borrowed_policy),
            ("prefix traces", borrowed_prefix),
        ):
            if not path.exists():
                raise ValueError(f"borrowed trajectory has no {label}: {path}")
        _write_json(run_root / "borrowed_trajectory.json", {
            "source": str(borrowed),
            "hermes_home": str(borrowed_home),
            "policy": str(borrowed_policy),
            "prefix_traces": str(borrowed_prefix),
            "reason_code": "suffix_policy_is_the_only_difference",
        })

    if borrowed is None:
        prefix_manifest = materialize_phase_manifest(source, split=split, phase="prefix")
        prefix_manifest_file = run_root / "manifests" / "prefix.yaml"
        prefix_manifest_file.parent.mkdir(parents=True, exist_ok=True)
        prefix_manifest_file.write_text(yaml.safe_dump(prefix_manifest, sort_keys=False), encoding="utf-8")

        if not dry_run:
            environment = _past_environment(
                base_url=base_url, api_key=api_key, auxiliary_model=meta_agent_model,
            )
            subprocess.run(
                _past_command(
                    past_bin=past_bin, past_root=past_root, sequence=prefix_manifest_file,
                    trace_dir=prefix_root, config=config, registry=registry, model=base_model,
                    api_key=api_key, base_url=base_url, policy_path=None,
                    port_offset=port_offset,
                    state_dir=run_root / run.state_directory / "prefix",
                    hermes_home_dir=run_root / "hermes_home" / "prefix",
                    artifact_dir=run_root / run.artifact_directory / "prefix",
                    native_hermes=native_hermes,
                ), cwd=past_root, check=True, env=environment,
            )
            _require_accepted_phase(prefix_root)

    feedback_view = effective_view
    policy = policy_root
    # Every condition that declares a feedback view gets a real update attempt.
    # The family's declared persistence surface is recorded, never enforced.
    if borrowed is not None:
        # The borrowed trajectory already carries the update's outcome, so this run
        # consumes it rather than producing a second, independently sampled one.
        receipt = AdaMemPolicyReceipt.from_payload(
            _read_json(borrowed / "policy_receipt.json"),
        )
        policy = AdaMemPolicy.from_payload(
            _read_json(borrowed / "policies" / "policy_active.json"),
        )
    elif feedback_view is None:
        receipt = AdaMemPolicyReceipt.static(split=split, policy=policy_root)
    else:
        if dry_run:
            # Derive the empty payload from the resolved channel set rather than
            # from the view's name, so that a custom subset cannot silently be
            # handed the wrong shape (e.g. trajectory fields for a view that
            # never asked for the trajectory channel).
            selected = resolve_feedback_channels(
                feedback_view=feedback_view,
                channels=selected_channels if feedback_view is AdaMemFeedbackView.CUSTOM else None,
            )
            feedback: dict[str, object] = {}
            if "terminal_outcome" in selected:
                feedback["terminal_outcome"] = {
                    "graded_episode_count": 0, "passed_count": 0,
                    "failed_count": 0, "outcomes": [],
                }
            if "trajectory" in selected:
                feedback.update({"messages": [], "tool_calls": [], "visible_output": []})
        else:
            feedback = build_pure_process_feedback(
                feedback_view=feedback_view, trace_paths=_trace_paths(prefix_root),
                channels=selected_channels if feedback_view is AdaMemFeedbackView.CUSTOM else None,
            )
        if api_key is None and not dry_run:
            raise ValueError("AdaMem update requires an API key")
        updater_usage: dict[str, int | None] | None = None

        def reflect(request: Mapping[str, object]) -> str:
            nonlocal updater_usage
            if dry_run:
                return "{}"
            started = time.monotonic()
            content, updater_usage = _reflect_via_openai(
                request, api_key=api_key, base_url=base_url, model=meta_agent_model,
                max_tokens=1024, temperature=temperature,
            )
            assert updater_usage is not None
            updater_usage["latency_ms"] = max(0, int(round((time.monotonic() - started) * 1000)))
            return content

        result = update_policy(
            parent=policy_root, feedback_view=feedback_view, feedback=feedback,
            reflect=reflect,
            channels=selected_channels if feedback_view is AdaMemFeedbackView.CUSTOM else None,
        )
        policy = result.candidate_policy
        receipt = AdaMemPolicyReceipt.from_update(split=split, result=result)
        _write_json(run_root / "feedback_request.json", {
            "feedback_view": feedback_view.value,
            "feedback_digest": result.feedback_digest,
            "request_digest": result.request_digest,
            "feedback_channels": list(result.channels),
            "feedback_channel_digest": _channel_digest(result.channels),
        })
        if not dry_run:
            if updater_usage is None:
                raise RuntimeError("AdaMem updater did not return complete usage")
            _write_json(run_root / "updater_usage.json", updater_usage)
    policy_file = run_root / "policies" / "policy_active.json"
    # Which policy governs the suffix is the independent variable of the paired
    # operator arm, so it is a declared choice rather than a consequence of whether
    # the update happened to succeed.  ``updated`` is the default and the historical
    # behaviour.  ``root`` runs the identical prefix and performs the identical
    # update, then governs the suffix with the un-updated policy: the two arms then
    # differ in exactly one thing -- the binder the suffix runs under -- while their
    # prefix memory is written by the same policy from the same episodes.
    #
    # It exists because the cutover makes the operator otherwise unmeasurable: an
    # update activates between prefix and suffix, so the episodes it can govern are
    # already the evaluation ones, and any gain lands on persistence rather than on
    # the memory system's operator (docs/archive/legacy/agent_coordination.md R29).
    suffix_policy_file = policy_file
    if suffix_policy == "root":
        suffix_policy_file = run_root / "policies" / "policy_root_suffix.json"
        _write_json(suffix_policy_file, policy_root.payload())
    _write_json(policy_file, policy.payload())
    policy_updated = receipt.outcome == "updated"
    if suffix_policy == "root":
        _write_json(run_root / "policy_binding.json", {
            "binding_source": "static-writeback-root-declared",
            "policy_version": "root-v1",
            "adamem_policy_applied": False,
            "reason_code": "suffix_policy_declared_root",
            "update_outcome": receipt.outcome,
            "update_candidate_version": receipt.candidate_policy_version,
        })
    elif not policy_updated and not native_hermes:
        _write_json(run_root / "policy_binding.json", {
            "binding_source": "static-writeback-root",
            "policy_version": "root-v1",
            "adamem_policy_applied": False,
            "reason_code": receipt.reason_code,
        })
    else:
        if native_hermes:
            binding = bind_to_hermes_native(policy)
            _write_json(run_root / "policy_binding.json", {
                "binding_source": "hermes-native-adamem",
                **binding.payload(),
                "adamem_policy_applied": True,
            })
        else:
            binding = bind_to_static_writeback(policy)
            _write_json(run_root / "policy_binding.json", {
                "binding_source": "adamem",
                "policy_version": binding.policy_version,
                "policy_digest": binding.policy_digest,
                "artifact_id": binding.extraction_policy_artifact.artifact_id,
                "artifact_digest": binding.extraction_policy_artifact.artifact_digest,
                "binding_id": binding.binding.binding_id,
                "adamem_policy_applied": True,
            })
    _write_json(run_root / "policy_receipt.json", receipt.payload())

    if prefix_only:
        # Phase one of a replicate: produce the prefix state, the traces and the update's
        # outcome, then stop.  Two suffix arms borrow that one artifact, so each replicate
        # holds its prefix fixed while the operator varies -- the prefix is still a single
        # LLM sample, and replicating means sampling it again rather than reusing it.
        _write_json(run_root / "prefix_only.json", {
            "reason_code": "phase_one_of_a_borrowed_pair",
            "outcome": receipt.outcome,
            "candidate_policy_version": receipt.candidate_policy_version,
            "policy": str(run_root / "policies" / "policy_active.json"),
            "hermes_home": str(run_root / "hermes_home" / "prefix"),
            "prefix_traces": str(prefix_root),
        })
        return receipt

    # A borrowed run seeds its suffix from the reference trajectory's prefix home, so the
    # durable state both arms inherit is one artifact rather than two independent samples.
    prefix_home = (
        borrowed / "hermes_home" / "prefix" if borrowed is not None
        else run_root / "hermes_home" / "prefix"
    )
    suffix_manifest = materialize_phase_manifest(
        source, split=split, phase="suffix", initial_home_fixture_dir=str(prefix_home),
    )
    suffix_manifest_file = run_root / "manifests" / "suffix.yaml"
    # A borrowing run writes no prefix manifest, so the directory may not exist yet.
    suffix_manifest_file.parent.mkdir(parents=True, exist_ok=True)
    suffix_manifest_file.write_text(yaml.safe_dump(suffix_manifest, sort_keys=False), encoding="utf-8")
    if not dry_run:
        environment = _past_environment(
            base_url=base_url, api_key=api_key, auxiliary_model=meta_agent_model,
        )
        subprocess.run(
            _past_command(
                past_bin=past_bin, past_root=past_root, sequence=suffix_manifest_file,
                trace_dir=suffix_root, config=config, registry=registry, model=base_model,
                api_key=api_key, base_url=base_url,
                policy_path=(
                    suffix_policy_file
                    if (suffix_policy == "root" or policy_updated or native_hermes)
                    else None
                ),
                port_offset=port_offset,
                state_dir=run_root / run.state_directory / "suffix",
                hermes_home_dir=run_root / "hermes_home" / "suffix",
                artifact_dir=run_root / run.artifact_directory / "suffix",
                native_hermes=native_hermes,
            ), cwd=past_root, check=True, env=environment,
        )
        _require_accepted_phase(suffix_root)
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sequence", type=Path, required=True)
    parser.add_argument("--cutover-label", required=True)
    parser.add_argument("--condition", choices=[item.value for item in AdaMemCondition], required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--past-bin", type=Path, required=True)
    parser.add_argument("--past-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--base-model", default=FROZEN_MODEL_ID)
    parser.add_argument("--meta-agent-model", default=FROZEN_MODEL_ID)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--api-key-env", default="GPT_LUNA_API_KEY")
    parser.add_argument(
        "--feedback-channels",
        help="Comma-separated explicit AdaMem feedback channels (custom view).",
    )
    parser.add_argument(
        "--suffix-policy",
        choices=("updated", "root"),
        default="updated",
        help=(
            "Which policy governs the suffix.  'updated' (default) runs the update and "
            "uses its candidate; 'root' performs the identical prefix and update but "
            "governs the suffix with the un-updated policy, so two arms differing only "
            "in this flag isolate the memory system's operator from its persistence."
        ),
    )
    parser.add_argument(
        "--borrow-trajectory",
        type=Path,
        default=None,
        help=(
            "Reuse another run's prefix state, traces and policy instead of producing "
            "them here. Extraction and the update are LLM calls, so two runs given "
            "identical inputs still write different facts; pointing both arms of an "
            "operator comparison at one frozen trajectory makes the prefix identical and "
            "leaves the suffix policy as the only difference."
        ),
    )
    parser.add_argument(
        "--native-hermes",
        action="store_true",
        help=(
            "Bind the policy to hermes' own background memory review and its memory "
            "tool instead of the static-writeback extraction slot.  The formal L3 suite "
            "runs this surface, so a run meant to compare against that row needs it; the "
            "two surfaces render different prompts and are not interchangeable."
        ),
    )
    parser.add_argument(
        "--prefix-only",
        action="store_true",
        help=(
            "Produce the prefix state, traces and policy, then stop before the suffix. "
            "Phase one of a replicate: two suffix arms borrow this one artifact, so the "
            "prefix is held fixed within a replicate and resampled between replicates."
        ),
    )
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--port-offset", type=int, default=1000)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    condition = AdaMemCondition(args.condition)
    run = AdaMemRunSpec(
        run_id=args.run_id, condition=condition, replicate=1,
        state_directory="runtime-state", trace_directory="runtime-trace",
        artifact_directory="runtime-artifacts", mem0_collection="runtime-mem0",
    )
    common = dict(
        source_sequence=args.sequence.resolve(), run=run,
        cutover_label=args.cutover_label, output_root=args.output_root.resolve(),
        past_bin=args.past_bin.resolve(), past_root=args.past_root.resolve(),
        config=args.config.resolve(), registry=args.registry.resolve(),
        base_model=args.base_model, meta_agent_model=args.meta_agent_model,
        base_url=args.base_url, api_key=os.environ.get(args.api_key_env),
        update_budget=1, temperature=args.temperature, dry_run=args.dry_run,
        port_offset=args.port_offset,
        feedback_channels=_parse_feedback_channels(args.feedback_channels),
        suffix_policy=args.suffix_policy,
        borrow_trajectory=args.borrow_trajectory,
        prefix_only=args.prefix_only,
        native_hermes=args.native_hermes,
    )
    receipt = run_trajectory(condition=condition, **common)
    print(json.dumps(receipt.payload(), ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
