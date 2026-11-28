"""Command-line entry point for the HermesNative + AdaMem formal (L3) suite.

This module exists because the L3 pipeline was implemented as library functions
only (``hermes_native_formal_manifest`` / ``_materialization`` / ``_launcher`` /
``_aggregate`` all shipped without a ``__main__``), so there was no committed,
reproducible command to run the formal comparison.  Every subcommand below is a
thin argument-parsing wrapper: all real logic stays in those modules.

Subcommands, in the order they are meant to be run:

``build-manifest``
    Freeze a new native formal manifest from the frozen 26-family source
    manifest, stamping the *current* git revision.  Provider-free.
``audit-manifest``
    Re-validate a frozen manifest (identity, fixture digests, self-digest).
    Provider-free.
``materialize``
    Execute all 26 x 2 x 3 run identities with ``dry_run=True`` to prove the
    local wiring is sound before spending anything.  Provider-free.
``verify``
    Assert the post-gate-removal contract on a completed ``provider_runs``
    directory: every B2 run must carry ``output_decision_gate == "none"`` and
    no run may report a declared-surface abstention.  Provider-free.
``run``
    The actual provider-backed 26-family x 3-replicate comparison.
``aggregate``
    Macro aggregate over replicates (delegates to the existing aggregator).

Two hard-won requirements are enforced here rather than documented and hoped
for (see ``docs/archive/legacy/implementation_handoff_checklist.md`` section 7.2):

* ``--past-bin`` must be an **absolute** path, because the child process runs
  with ``cwd=past_root`` and the launcher splices ``str(past_bin)`` into an
  argv list verbatim.
* ``--registry`` must default to the PAST-Bench registry that the historical
  runs actually used.  RSIMem's own ``configs/agents.yaml`` has no ``hermes``
  entry and matches zero historical runs.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping

from .adamem_validation_manifest import load, write
from .hermes_native_formal_aggregate import aggregate_formal_run
from .hermes_native_formal_launcher import run_formal_suite
from .hermes_native_formal_manifest import SCHEMA as MANIFEST_SCHEMA
from .hermes_native_formal_manifest import audit_formal_manifest, build_formal_manifest
from .hermes_native_formal_materialization import materialize_formal_runs

DEFAULT_SOURCE_FORMAL_MANIFEST = Path("outputs/adamem_full_suite_20260908/formal_manifest.json")
DEFAULT_PAST_ROOT = Path("benchmarks/past-bench")
DEFAULT_PAST_CONFIG = Path("benchmarks/past-bench/config.yaml")
#: The registry the historical runs used.  Digests of both defaults were checked
#: against the frozen 26-family runs: config ``e3b97e81...``, registry ``1fbdf1b8...``.
DEFAULT_REGISTRY = Path("benchmarks/past-bench/configs/agents.yaml")
DEFAULT_BASE_URL = "https://kuaipao.ai/v1"
DEFAULT_API_KEY_ENV = "GPT_LUNA_API_KEY"

#: A run whose binding cites this reason abstained on benchmark-declared task
#: metadata, which the framework forbids (checklist section 3.1.1).
DECLARED_METADATA_ABSTENTION_REASON = "semantic_extraction_surface_unavailable"


def _code_revision(repo_root: Path) -> dict[str, object]:
    """Capture the revision the manifest must bind to."""

    def git(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", *args], cwd=repo_root, check=True,
                capture_output=True, text=True,
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return ""

    return {
        "git_revision": git("rev-parse", "HEAD"),
        "working_tree": "clean" if git("status", "--porcelain=v1") == "" else "dirty",
    }


def _require_absolute(path: Path, flag: str) -> Path:
    resolved = path.expanduser().resolve()
    if not resolved.is_absolute():  # defensive: resolve() is absolute for real paths
        raise SystemExit(f"{flag} must be an absolute path")
    return resolved


def _manifest_output_root(manifest: Mapping[str, Any]) -> Path:
    root = manifest.get("output_root")
    if not isinstance(root, str) or not root:
        raise SystemExit("manifest does not record an output_root")
    return Path(root)


def cmd_build_manifest(args: argparse.Namespace) -> int:
    repo_root = Path.cwd()
    output_root = args.output_root.expanduser().resolve()
    manifest = build_formal_manifest(
        source_formal_manifest=args.source_formal_manifest.expanduser().resolve(),
        output_root=output_root,
        code_revision=_code_revision(repo_root),
        base_url=args.base_url,
        base_model=args.base_model,
    )
    target = output_root / "formal_manifest.json"
    write(target, manifest)
    audit_formal_manifest(target)
    print(json.dumps({
        "schema": manifest["schema"], "manifest": str(target),
        "manifest_digest": manifest["manifest_digest"],
        "code_revision": manifest["code_revision"],
        "base_url": manifest["base_url"], "family_count": manifest["family_count"],
    }, ensure_ascii=True, sort_keys=True))
    return 0


def cmd_audit_manifest(args: argparse.Namespace) -> int:
    print(json.dumps(
        audit_formal_manifest(args.manifest.expanduser().resolve()),
        ensure_ascii=True, sort_keys=True,
    ))
    return 0


def _phase_paths(args: argparse.Namespace, manifest: Mapping[str, Any]) -> dict[str, Any]:
    base = args.past_root.expanduser().resolve()
    return {
        "past_bin": _require_absolute(args.past_bin, "--past-bin"),
        "past_root": base,
        "config": (args.config or DEFAULT_PAST_CONFIG).expanduser().resolve(),
        "registry": (args.registry or DEFAULT_REGISTRY).expanduser().resolve(),
        "output_root": _manifest_output_root(manifest),
    }


def cmd_materialize(args: argparse.Namespace) -> int:
    manifest_path = args.manifest.expanduser().resolve()
    manifest = load(manifest_path)
    paths = _phase_paths(args, manifest)
    report = materialize_formal_runs(
        manifest_path=manifest_path,
        output_root=paths["output_root"] / "materialization",
        past_bin=paths["past_bin"], past_root=paths["past_root"],
        config=paths["config"], registry=paths["registry"],
    )
    print(json.dumps({
        "accepted": report["accepted"], "provider_free": report["provider_free"],
        "run_identity_count": report["run_identity_count"],
    }, ensure_ascii=True, sort_keys=True))
    return 0


def _iter_run_dirs(root: Path) -> list[Path]:
    return sorted(
        path for path in root.glob("*/adamem-run.*")
        if path.is_dir() and (path / "run_manifest.json").is_file()
    )


def cmd_verify(args: argparse.Namespace) -> int:
    """Assert the post-gate-removal contract on a provider_runs directory."""
    runs_root = args.runs_root.expanduser().resolve()
    run_dirs = _iter_run_dirs(runs_root)
    if not run_dirs:
        raise SystemExit(f"no run directories found under {runs_root}")
    problems: list[str] = []
    b2_total = b2_gated = abstentions = 0
    for run_dir in run_dirs:
        manifest = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
        label = manifest.get("condition")
        binding_path = run_dir / "policy_binding.json"
        binding = json.loads(binding_path.read_text(encoding="utf-8")) if binding_path.is_file() else {}
        if binding.get("reason_code") == DECLARED_METADATA_ABSTENTION_REASON:
            abstentions += 1
            problems.append(f"{run_dir.name}: declared-metadata abstention")
        if label != "HermesNative + AdaMem":
            continue
        b2_total += 1
        if manifest.get("output_decision_gate") != "none":
            b2_gated += 1
            problems.append(
                f"{run_dir.name}: output_decision_gate="
                f"{manifest.get('output_decision_gate')!r}, expected 'none'"
            )
        for field in (
            "declared_persistence_surfaces",
            "declared_persistence_surfaces_complete",
            "declared_surface_is_semantic_only",
        ):
            if field not in manifest:
                problems.append(f"{run_dir.name}: run_manifest lacks {field}")
    report = {
        "schema": "rsimem-hermes-native-formal-gate-verification-v1",
        "runs_root": str(runs_root), "run_count": len(run_dirs),
        "b2_run_count": b2_total, "gated_b2_run_count": b2_gated,
        "declared_metadata_abstentions": abstentions,
        "accepted": not problems, "problems": problems[:20],
        "problem_count": len(problems),
    }
    print(json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2))
    return 0 if not problems else 1


def cmd_run(args: argparse.Namespace) -> int:
    manifest_path = args.manifest.expanduser().resolve()
    manifest = load(manifest_path)
    paths = _phase_paths(args, manifest)
    api_key = os.environ.get(args.api_key_env)
    if not api_key:
        raise SystemExit(f"environment variable {args.api_key_env} is not set")
    progress = run_formal_suite(
        manifest_path=manifest_path,
        output_root=paths["output_root"] / "provider_runs",
        past_bin=paths["past_bin"], past_root=paths["past_root"],
        config=paths["config"], registry=paths["registry"], api_key=api_key,
        suffix_policy=args.suffix_policy,
    )
    print(json.dumps({
        "status": progress.get("status"),
        "families": len(progress.get("families", [])),
    }, ensure_ascii=True, sort_keys=True))
    return 0


def cmd_aggregate(args: argparse.Namespace) -> int:
    manifest_path = args.manifest.expanduser().resolve()
    manifest = load(manifest_path)
    root = _manifest_output_root(manifest) / "provider_runs"
    report = aggregate_formal_run(
        manifest_path=manifest_path, output_root=root,
        output_path=args.output or (root / "formal_aggregate.json"),
    )
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))
    return 0


def _add_phase_paths(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--past-bin", type=Path, required=True,
        help="ABSOLUTE path to the PAST-Bench executable (child runs with cwd=past_root)",
    )
    parser.add_argument("--past-root", type=Path, default=DEFAULT_PAST_ROOT)
    parser.add_argument(
        "--config", type=Path, default=None,
        help=f"defaults to {DEFAULT_PAST_CONFIG} (digest matches the historical runs)",
    )
    parser.add_argument(
        "--registry", type=Path, default=None,
        help=f"defaults to {DEFAULT_REGISTRY} (the registry the historical runs used)",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build-manifest", help="freeze a native formal manifest at the current revision")
    build.add_argument("--source-formal-manifest", type=Path, default=DEFAULT_SOURCE_FORMAL_MANIFEST)
    build.add_argument("--output-root", type=Path, required=True)
    build.add_argument("--base-url", default=DEFAULT_BASE_URL)
    build.add_argument("--base-model", default="gpt-5.6-terra")
    build.set_defaults(func=cmd_build_manifest)

    audit = sub.add_parser("audit-manifest", help="re-validate a frozen manifest")
    audit.add_argument("--manifest", type=Path, required=True)
    audit.set_defaults(func=cmd_audit_manifest)

    materialize = sub.add_parser("materialize", help="provider-free identity materialization")
    materialize.add_argument("--manifest", type=Path, required=True)
    _add_phase_paths(materialize)
    materialize.set_defaults(func=cmd_materialize)

    verify = sub.add_parser("verify", help="assert the no-output-gate contract on completed runs")
    verify.add_argument("--runs-root", type=Path, required=True)
    verify.set_defaults(func=cmd_verify)

    run = sub.add_parser("run", help="run the provider-backed formal suite")
    run.add_argument("--manifest", type=Path, required=True)
    _add_phase_paths(run)
    run.add_argument("--api-key-env", default=DEFAULT_API_KEY_ENV)
    run.add_argument(
        "--suffix-policy",
        choices=("updated", "root"),
        default="updated",
        help=(
            "Which policy governs every run's suffix.  'updated' (default) uses the "
            "update's candidate; 'root' performs the identical prefix and update but "
            "governs the suffix with the un-updated policy, so two sweeps differing "
            "only in this flag isolate the memory system's operator from persistence."
        ),
    )
    run.set_defaults(func=cmd_run)

    aggregate = sub.add_parser("aggregate", help="macro aggregate over replicates")
    aggregate.add_argument("--manifest", type=Path, required=True)
    aggregate.add_argument("--output", type=Path, default=None)
    aggregate.set_defaults(func=cmd_aggregate)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["MANIFEST_SCHEMA", "main"]
