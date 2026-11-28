"""The paired persistence control must survive an agent that carries a policy.

``build_hermes_extra_body`` correctly refuses to attach a semantic-memory policy
when persistence is disabled ("Hermes-native AdaMem policy requires native
semantic memory").  The paired control run (``--compare-no-persistence``) shares
one ``sequence`` object across its variants, so without scoping the policy to the
variants that actually have a store, the ``without_persistence`` variant aborts
before it can run and no ``sequence_comparison.json`` is produced -- which in turn
makes ``past-bench v2-report`` fail, and with it every ``FamilyEvolveScore``.

These tests pin both halves: the validation must stay fail-closed, and the
scoping must let both variants build.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from past_bench.runner.self_evolve import build_hermes_extra_body

CLI = Path(__file__).resolve().parents[2] / "benchmarks/past-bench/src/past_bench/cli.py"


def _kwargs(tmp_path: Path, *, policy: str) -> dict[str, object]:
    home = tmp_path / "home"
    artifacts = tmp_path / "artifacts"
    home.mkdir(exist_ok=True)
    artifacts.mkdir(exist_ok=True)
    return {
        "home_dir": home,
        "artifacts_dir": artifacts,
        "memory_enabled": True,
        "user_profile_enabled": True,
        "skills_enabled": True,
        "session_search_enabled": True,
        "memory_nudge_interval": 1,
        "memory_flush_min_turns": 1,
        "skill_creation_nudge_interval": 1,
        "background_review_wait_s": 5.0,
        "rsimem_hermes_adamem_policy_source_path": policy,
    }


def test_a_semantic_policy_without_persistence_is_still_rejected(tmp_path: Path) -> None:
    """The validation itself must stay fail-closed for genuine misconfiguration."""
    policy = tmp_path / "policy.json"
    policy.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="requires native semantic memory"):
        build_hermes_extra_body(
            persistence_enabled=False, **_kwargs(tmp_path, policy=str(policy))
        )


def test_clearing_the_policy_lets_both_paired_variants_build(tmp_path: Path) -> None:
    """Simulate the CLI's per-variant scoping; both halves must build."""
    policy = tmp_path / "policy.json"
    policy.write_text("{}", encoding="utf-8")
    saved = str(policy)
    for label, persistence_enabled in (("with_persistence", True), ("without_persistence", False)):
        scoped = saved if persistence_enabled else ""
        body = build_hermes_extra_body(
            persistence_enabled=persistence_enabled,
            **_kwargs(tmp_path, policy=scoped),
        )
        assert isinstance(body, dict), label
        # the without-variant must not carry a native extraction policy
        payload = str(body)
        if persistence_enabled:
            assert "native_semantic_extraction" in payload, label
        else:
            assert "native_semantic_extraction" not in payload, label


def test_the_cli_scopes_the_policy_per_variant() -> None:
    """Regression guard: cold pre-pass and paired variants both scope policy."""
    source = CLI.read_text(encoding="utf-8")
    assert "_rsimem_saved_hermes_policy" in source
    assert "if persistence_enabled else \"\"" in source
    cold_prepass = source.index(
        "if persistence_backend is not None and any(ep.shared_cold_run for ep in sequence.episodes):"
    )
    assert source.index(
        'sequence.hermes.rsimem_hermes_adamem_policy_source_path = ""', cold_prepass
    ) < source.index("# ── end shared cold pre-pass")
    assert source.index(
        "sequence.hermes.rsimem_hermes_adamem_policy_source_path = _rsimem_saved_hermes_policy",
        cold_prepass,
    ) < source.index("for variant_label, persistence_enabled in variants:", cold_prepass)


# -- the same requirement on the static (non-native) policy path -----------------------------
#
# The native policy was scoped first and the static one was missed, so a run on the static
# path -- which is what the AdaMem B2 condition uses -- died in the suffix's
# without-persistence variant with "AdaMem policy requires enabled static semantic
# writeback", after the prefix had already run and the update had already been paid for.
# One requirement, two flags, and scoping only one of them is the same bug.


def _static_kwargs(tmp_path: Path, *, policy: str) -> dict[str, object]:
    kwargs = _kwargs(tmp_path, policy="")
    kwargs.pop("rsimem_hermes_adamem_policy_source_path")
    kwargs["rsimem_adamem_policy_source_path"] = policy
    return kwargs


def test_a_static_policy_without_writeback_is_still_rejected(tmp_path: Path) -> None:
    """The static validation must stay fail-closed for genuine misconfiguration."""

    policy = tmp_path / "policy.json"
    policy.write_text("{}", encoding="utf-8")

    with pytest.raises(ValueError, match="requires enabled static semantic writeback"):
        build_hermes_extra_body(
            persistence_enabled=False,
            rsimem_semantic_writeback_mode="disabled",
            **_static_kwargs(tmp_path, policy=str(policy)),
        )


def test_scoping_the_static_policy_lets_the_control_variant_build(tmp_path: Path) -> None:
    """The regression: the without-persistence variant must build once the policy is cleared."""

    policy = tmp_path / "policy.json"
    policy.write_text("{}", encoding="utf-8")
    saved = str(policy)

    for label, persistence_enabled in (("with_persistence", True), ("without_persistence", False)):
        scoped = saved if persistence_enabled else ""
        body = build_hermes_extra_body(
            persistence_enabled=persistence_enabled,
            rsimem_mode="native+ledger",
            rsimem_semantic_writeback_mode="static" if persistence_enabled else "disabled",
            **_static_kwargs(tmp_path, policy=scoped),
        )
        assert isinstance(body, dict), label
        rendered = str(body)
        if persistence_enabled:
            assert "adamem_policy_path" in rendered, label
        else:
            assert "adamem_policy_path" not in rendered, label


def test_the_cli_scopes_the_static_policy_per_variant_too() -> None:
    """Regression guard: the static policy needs the same three touch points as the native
    one -- the save, the cold-pass clear, and the per-variant scope.  A future policy that
    adds only two of them fails here rather than after a paid run."""

    source = CLI.read_text(encoding="utf-8")

    assert "_rsimem_saved_static_policy" in source
    cold_prepass = source.index(
        "if persistence_backend is not None and any(ep.shared_cold_run for ep in sequence.episodes):"
    )
    variant_loop = source.index("for variant_label, persistence_enabled in variants:", cold_prepass)

    # the cold pre-pass clears it
    assert source.index(
        'sequence.hermes.rsimem_adamem_policy_source_path = ""', cold_prepass
    ) < source.index("# ── end shared cold pre-pass")
    # it is restored before the variant loop
    assert source.index(
        "sequence.hermes.rsimem_adamem_policy_source_path = _rsimem_saved_static_policy",
        cold_prepass,
    ) < variant_loop
    # and scoped inside it
    assert source.index(
        "sequence.hermes.rsimem_adamem_policy_source_path = (\n            _rsimem_saved_static_policy if persistence_enabled else \"\"\n        )",
        variant_loop,
    ) > variant_loop
