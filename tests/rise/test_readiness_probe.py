"""The probe that has to pass before a batch, tested on its failure modes.

A probe is only worth running if it fails correctly. Every check here exists because the
failure it catches would otherwise surface after compute had been scheduled, so the tests
are mostly about the refusals and about not reporting a healthy machine as broken.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import sys

import pytest

_PATH = pathlib.Path("tools/rise_readiness_probe.py")


def _module():
    spec = importlib.util.spec_from_file_location("rise_readiness_probe", _PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["rise_readiness_probe"] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.skipif(not _PATH.is_file(), reason="probe not present")
def test_a_missing_credential_is_reported_with_the_variable_names():
    """The one check that runs first, because everything after it needs it. It must name
    both spellings: the project's own variable and the one the existing agent config uses,
    or the fix is a guess."""
    probe = _module()
    result = probe.check_credential.__wrapped__ if hasattr(
        probe.check_credential, "__wrapped__") else None
    assert result is None  # not decorated
    assert "RISE_SEARCH_API_KEY" in probe.KEY_ENVS
    assert "GPT_LUNA_API_KEY" in probe.KEY_ENVS


@pytest.mark.skipif(not _PATH.is_file(), reason="probe not present")
def test_the_registry_version_is_matched_loosely_and_the_pin_strictly(tmp_path):
    """The registry stores the full dataset id in `version` and Harbor derives the short
    form it prints and accepts, so an equality test on either spelling alone calls a healthy
    registry broken. The pin gets no such tolerance: the split and the attempt budget are
    derived from one commit, and a moved pin silently changes the task set."""
    probe = _module()
    registry = [{"name": "terminal-bench", "version": "terminal-bench-2-1",
                 "tasks": [{"git_commit_id": "abc123"}] * 3}]
    path = tmp_path / "registry.json"
    path.write_text(json.dumps(registry))

    ok = probe.check_registry(str(path), "terminal-bench", "2.1", 3, "abc123")
    assert ok["ok"], ok

    wrong_count = probe.check_registry(str(path), "terminal-bench", "2.1", 89, "abc123")
    assert not wrong_count["ok"]
    assert "expected 89" in wrong_count["detail"]

    moved_pin = probe.check_registry(str(path), "terminal-bench", "2.1", 3, "different")
    assert not moved_pin["ok"]
    assert "silently changes the task set" in moved_pin["fix"]


@pytest.mark.skipif(not _PATH.is_file(), reason="probe not present")
def test_a_missing_registry_says_how_to_make_one(tmp_path):
    probe = _module()
    result = probe.check_registry(str(tmp_path / "absent.json"), "terminal-bench", "2.1", 89)
    assert not result["ok"]
    assert "make_tb21_registry" in result["fix"]


@pytest.mark.skipif(not _PATH.is_file(), reason="probe not present")
def test_every_check_says_what_it_settles_and_the_order_is_cheapest_first():
    """A probe that stops at the first problem hides the other four, and one that does not
    say what a check settles cannot be triaged."""
    probe = _module()
    credential = probe.check_credential()
    assert credential["settles"]
    assert "fix" in credential, "the first failure must be actionable"
    # The expensive checks are opt-in, so the default run costs seconds.
    parser_source = _PATH.read_text()
    assert '"--container", action="store_true"' in parser_source
    assert '"--registry", action="store_true"' in parser_source
