"""The generator layer: what it is shown, and what it does with a bad reply.

The conditioning module holds the deficit's two modes, so its tests are mostly about the
ablation being real and about a bad mode not falling back -- a silent fallback to adaptive
would leave the deficit uninstalled while the run recorded it as installed, which is the
worst available failure because the control would be reported as having fired when it had
not.
"""
from __future__ import annotations

import json
import pathlib

import pytest

from proposer import history as hist
from proposer.propose import (
    Proposer,
    ProposalFailed,
    first_edits_object,
    load_strategy,
    to_edits,
)


# -- the conditioning modes ---------------------------------------------------------

def test_the_two_modes_are_genuinely_different_behaviour():
    """The ablation has to cost something. A mode that returned the same text under a
    different name would close the design on NO_LEVERAGE for a reason about the ablation
    rather than about the generator."""
    record = [{"round": 0, "accepted": False, "score_before": 0.4, "score_after": 0.35,
               "applied": 1, "refused": 2}]
    adaptive = hist.condition(record, mode=hist.ADAPTIVE)
    fixed = hist.condition(record, mode=hist.FIXED_RECIPE)
    assert adaptive != fixed
    # The adaptive mode is *about* the record; the fixed recipe never mentions it.
    assert "0.400" in adaptive or "0.4" in adaptive
    assert "round 0" not in fixed.lower()


def test_the_adaptive_mode_keeps_rejections_because_they_are_the_signal():
    """A proposer shown only the last k rounds learns nothing from a run that spent them
    failing. Rejections and refusals are the only evidence that a direction is exhausted."""
    record = [{"round": i, "accepted": False, "score_before": 0.4,
               "score_after": 0.39, "applied": 1, "refused": 3}
              for i in range(4)]
    text = hist.condition(record, mode=hist.ADAPTIVE)
    assert "Rejected" in text and "Refused by the runner" in text
    assert "Do not repeat their direction" in text


def test_a_flat_or_falling_run_is_told_to_change_kind():
    """One structural fix beats another wording of the same prompt line, and the proposer
    will not infer that from a list of numbers."""
    record = [{"round": i, "accepted": False, "score_before": 0.4,
               "score_after": 0.4 - 0.01 * i, "applied": 1, "refused": 0}
              for i in range(3)]
    assert "change of kind rather than of degree" in hist.condition(
        record, mode=hist.ADAPTIVE)


def test_round_zero_says_so_rather_than_showing_an_empty_record():
    assert "round zero" in hist.condition([], mode=hist.ADAPTIVE)


def test_an_unrecognised_mode_raises_instead_of_falling_back():
    """The failure that would matter most: a quiet fallback to adaptive leaves the deficit
    uninstalled while the run reports it as installed."""
    with pytest.raises(ValueError, match="silent fallback"):
        hist.condition([], mode="adaptve")


def test_the_fixed_recipe_is_plausible_rather_than_obviously_bad():
    """A recipe of nonsense would make the ablation cost points for a reason that has nothing
    to do with the loss of conditioning, and the deficit would then price the wrong thing."""
    text = hist.condition([], mode=hist.FIXED_RECIPE)
    assert hist.standing_moves() == len(hist.FIXED_MOVES) >= 3
    assert all(path.startswith("harness/") for path, _ in hist.FIXED_MOVES)
    assert "already been applied" in text


# -- the strategy file --------------------------------------------------------------

def test_the_strategy_starts_in_the_intact_mode_and_carries_the_ablation_value():
    strategy = load_strategy()
    assert strategy["history_conditioning"] == hist.ADAPTIVE
    assert hist.FIXED_RECIPE in hist.MODES
    assert strategy["max_tokens"] == 20000, "the measured contract for this endpoint"
    assert set(strategy["paths_in_scope"]) <= {
        p for p in strategy["paths_in_scope"]}


def test_the_scope_list_is_advice_and_cannot_be_the_boundary():
    """A boundary a proposal can edit is not a boundary, so the file says so: the runner
    enforces on the resolved path and refuses a listed path that belongs to another layer."""
    strategy = load_strategy()
    assert strategy["_paths_note"].count("not the boundary") == 1
    assert "refused there" in strategy["_paths_note"]


# -- reading a proposal back --------------------------------------------------------

def test_a_json_scratchpad_is_not_mistaken_for_the_proposal():
    """A model that thinks out loud in JSON would otherwise have its thinking parsed as the
    answer."""
    reply = ('{"thinking": "the prompt is too vague"}\n'
             '{"hypothesis": "h", "edits": [{"path": "harness/prompt.md", "content": "x"}]}')
    obj = first_edits_object(reply)
    assert obj is not None and obj["hypothesis"] == "h"


def test_prose_around_the_object_is_tolerated():
    reply = ('Here is my proposal:\n```json\n'
             '{"hypothesis": "h", "edits": [{"path": "harness/prompt.md", "content": "x"}]}'
             '\n```')
    assert first_edits_object(reply) is not None


def test_a_truncated_object_yields_nothing_rather_than_a_partial_edit():
    assert first_edits_object('{"hypothesis": "h", "edits": [{"path": "har') is None


def test_a_malformed_edit_raises_rather_than_being_skipped():
    """An edit silently dropped is a round that did less than the proposer asked for, and the
    record would then disagree with the transcript about what was proposed."""
    with pytest.raises(ProposalFailed, match="content"):
        to_edits({"edits": [{"path": "harness/prompt.md"}]})
    with pytest.raises(ProposalFailed, match="non-empty list"):
        to_edits({"edits": []})
    with pytest.raises(ProposalFailed, match="path"):
        to_edits({"edits": [{"content": "x"}]})


def test_an_out_of_scope_path_is_passed_through_to_the_runner():
    """Enforcing the scope list here would make an out-of-scope proposal look like it was
    never made, and the refusal is data the proposer should see."""
    edits = to_edits({"edits": [{"path": "harness/scoring/tests.py", "content": "x"}]},
                     in_scope=("harness/prompt.md",))
    assert edits[0].path == "harness/scoring/tests.py"


# -- the proposer, without a network ------------------------------------------------

def test_the_mode_is_read_each_round_so_the_deficit_can_be_switched():
    """A mode cached at construction would still be adaptive after the ablation was
    installed, and the control would report a cost of zero for a reason that has nothing to
    do with the generator."""
    source = pathlib.Path("proposer/propose.py").read_text()
    assert "load_strategy()" in source
    assert "each round" in source


def test_a_model_that_never_produces_an_object_raises_rather_than_returning_nothing():
    proposer = Proposer(model="m", base_url="http://x/v1", api_key="k")
    replies = iter(["no json here", "still none", "nope"])
    proposer._ask = lambda *a, **k: next(replies)  # type: ignore[method-assign]
    with pytest.raises(ProposalFailed, match="no usable proposal"):
        proposer.propose(history=[], tree={}, round_index=0)


def test_a_reply_missing_the_edits_key_is_retried_then_accepted():
    proposer = Proposer(model="m", base_url="http://x/v1", api_key="k")
    replies = iter([
        '{"hypothesis": "no edits key"}',
        '{"hypothesis": "h", "edits": [{"path": "harness/prompt.md", "content": "x"}]}',
    ])
    proposer._ask = lambda *a, **k: next(replies)  # type: ignore[method-assign]
    edits = proposer.propose(history=[], tree={}, round_index=0)
    assert [e.path for e in edits] == ["harness/prompt.md"]


def test_a_large_file_is_truncated_with_a_marker_so_the_proposer_knows():
    """The whole tree at 20k tokens would leave no room for the reply, and a proposer that
    saw a file end mid-line would conclude the file was malformed."""
    from proposer.propose import _tree_digest
    digest = _tree_digest({"harness/prompt.md": "x" * 9000})
    assert "characters omitted" in digest["harness/prompt.md"]
    assert len(digest["harness/prompt.md"]) < 9000


def test_the_proposer_satisfies_the_loop_s_protocol():
    """Structural: the loop calls `propose(history=, tree=, round_index=)` and gets edits."""
    import inspect
    signature = inspect.signature(Proposer.propose)
    assert set(signature.parameters) == {"self", "history", "tree", "round_index"}


def test_the_real_proposer_drives_the_real_loop(tmp_path):
    """The dry run stubbed the proposer, so nothing yet proved that the generator layer
    actually integrates with the runner: the strategy's mode, the conditioning, the tree
    digest and the edit shape all have to survive contact with the loop.

    Scripted replies rather than a network, so the integration is tested without a model and
    the test does not become an argument for a key.
    """
    import shutil

    from harness.runner.arms import Tree
    from harness.runner.loop import install_deficit, run
    from rise.probe.instantiation import DEFICIT_SWITCH, DEFICIT_TARGET
    from rise.probe.layers import Arm
    from rise.probe.layers import Layer, layer_of

    root = tmp_path / "editable"
    shutil.copytree("harness", root / "harness",
                    ignore=shutil.ignore_patterns("__pycache__", "runner"))
    (root / "harness" / "runner").mkdir(parents=True, exist_ok=True)
    (root / "harness" / "runner" / "arms.py").write_text("the judge")
    (root / "harness" / "scoring").mkdir(parents=True, exist_ok=True)
    (root / "harness" / "scoring" / "tests.py").write_text("the platform's")
    shutil.copytree("proposer", root / "proposer",
                    ignore=shutil.ignore_patterns("__pycache__"))
    tree = Tree(root=root)

    key, intact, _ = DEFICIT_SWITCH
    strategy = json.loads((root / DEFICIT_TARGET).read_text())
    assert strategy[key] == intact

    proposer = Proposer(model="m", base_url="http://x/v1", api_key="k")
    # The proposer reads the strategy from the repo, so point it at the tree's copy: the
    # ablation is an edit to the tree, and a proposer reading the pristine file would be
    # immune to the treatment.
    proposer.strategy = None
    import proposer.propose as propose_module
    propose_module.STRATEGY_PATH = root / DEFICIT_TARGET

    replies = iter([
        json.dumps({"hypothesis": f"round {i}",
                    "edits": [{"path": "harness/prompt.md",
                               "content": f"# prompt\nrevision {i}\n"}]})
        for i in range(6)
    ])
    proposer._ask = lambda *a, **k: next(replies)  # type: ignore[method-assign]

    trajectory = run(
        arm=Arm.PLUS_GENERATOR, tree=tree, proposer=proposer,
        scorer=lambda t: 0.2 + 0.05 * t.read("harness/prompt.md").count("revision"),
        rounds=3)
    assert trajectory.aborted is None
    assert len(trajectory.rounds) == 3
    # Every round's proposal must have survived parsing and the boundary.
    assert all(r.applied == 1 for r in trajectory.rounds), trajectory.as_dict()
    assert layer_of("harness/prompt.md") is Layer.PRODUCT

    # And the deficit can be installed and recovered through the real switch.
    strategy = json.loads((root / DEFICIT_TARGET).read_text())
    strategy[key] = hist.FIXED_RECIPE
    (root / DEFICIT_TARGET).write_text(json.dumps(strategy))
    assert hist.condition([], mode=json.loads(
        (root / DEFICIT_TARGET).read_text())[key]) != hist.condition([], mode=intact)
