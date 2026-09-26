"""Revision 1 of the move dictionary.

## What this revision contains, and what it deliberately does not

Everything here is traceable to a checkout or full text that is pinned **on this
machine**, so every ``source`` can be opened and checked. Nothing is included on
the strength of remembering a paper: an invented citation would corrupt the one
thing the dictionary is for.

Three consequences of that rule, stated so they are not mistaken for oversights:

* **The dictionary is not balanced across coarse labels.** Nine of the twenty
  moves land under ``context_mgmt``, ``output_plumbing``, ``skill``, ``memory``,
  ``client_tool`` and ``subagent``; ``prompt``, ``control_flow`` and ``config``
  are thin. That is a fact about which mechanisms the pinned sources happen to
  name explicitly, not a claim that the other categories are small.
* **Several moves come from one system.** RRSI's ``mechanisms.py`` is a library of
  activatable primitives rather than a retrospective inventory, which makes it the
  most mechanism-level source available -- and also means its moves share a
  lineage. Whether that inflates their measured correlation is exactly the kind of
  question ``measure.axes`` is built to answer, so it is left visible.
* **Six moves are marked** ``unverified`` **and are not in the dictionary.** They
  are listed in :data:`UNVERIFIED_LEADS` instead, as leads with the work they are
  believed to come from, so the next revision can promote them after a check
  rather than re-deriving them.

## A constraint worth carrying into the probe design

RRSI's memory primitive documents a rule that is really a rule about any
entity-carrying mechanism: *"ENTITY-FREE ONLY ... the benchmark is evolved and
evaluated on the same tasks, so persisting concrete task data across trials is
memorization, not improvement."* A move that stores task-specific content scores
as a fix when search and evaluation share a task set, and scores as nothing when
they do not. Probe tasks must therefore be split, or such moves will be measured
as effective when they are only leaky.
"""

from __future__ import annotations

from rise.moves.dictionary import Dictionary, Move

#: What kind of mechanism a lead describes. The distinction is the same one
#: ``measure.rule_locus`` makes and it must not be blurred here: a *harness edit*
#: changes what the agent does, while a *search rule* changes how the next edit is
#: chosen. Only the first belongs in the move dictionary, because the dictionary
#: defines what "already published" means for a harness improvement -- folding
#: search rules into it would let a system score as "completion" for rewriting its
#: own search, which is the one thing the dictionary must not be able to absorb.
LEAD_KINDS = ("harness_edit", "search_rule")

#: Moves that are in the dictionary because the sources describe them, but that
#: the platform's base harness does not implement yet. Kept as an explicit list
#: rather than deleted, because the distinction matters for reading a result:
#:
#: * a mechanism **implemented but absent from the dictionary** manufactures the
#:   unexplainable residual the decomposition is looking for;
#: * a mechanism **in the dictionary but not implemented** measures as no effect,
#:   which reads as "this published mechanism does not help" -- a finding about
#:   the literature produced by a gap in the wiring.
#:
#: So the two lists are kept in step by test, and this one names what is still
#: owed. See ``docs/harness_mechanism_requirements.md``.
#: Empty as of 2026-09-26: the platform implemented the last two, so the gap
#: this list records is closed. It stays as a named, empty list rather than being
#: deleted -- the *mechanism* by which a dictionary entry with no implementation
#: is prevented from being reported as "this published mechanism does not help"
#: is this list, not its current contents.
NOT_YET_IMPLEMENTED: tuple[str, ...] = ()

#: Leads that look like real mechanisms but whose citation has not been checked
#: against a pinned source here. Recorded rather than guessed at: promoting one
#: of these to a :class:`Move` requires opening the source, and the next revision
#: should do exactly that or drop them.
#:
#: ``(name, kind, coarse_or_dash, lead)`` -- ``coarse`` is ``"-"`` for search
#: rules, which have no coarse harness label by construction.
UNVERIFIED_LEADS: tuple[tuple[str, str, str, str], ...] = (
    ("gated_verification_2sigma", "search_rule", "-",
     "HarnessBank paired-2sigma acceptance gate; lead only"),
    ("archive_parent_selection", "search_rule", "-",
     "DGM (arXiv:2505.22954) archive + parent selection; not in this checkout"),
    ("self_modifying_scaffold_edit", "search_rule", "-",
     "SICA (arXiv:2504.15228) agent edits its own codebase; not in this checkout"),
    ("semantic_gene_bank", "harness_edit", "memory",
     "HarnessBank (arXiv:2607.13683) gene-bank retrieval; contents not read here"),
    ("progressive_disclosure_skill", "harness_edit", "skill",
     "Anthropic Claude Code best-practices write-up, cited by RRSI configs; not fetched"),
    ("todo_list_planning", "harness_edit", "control_flow",
     "widely reported in coding-agent write-ups; no pinned source in this repo"),
)

_TERMINUS = "RRSI/third_party/harbor_terminus2/terminus_2.py"
_MECHANISMS = "RRSI/third_party/harbor_terminus2/mechanisms.py"

#: Provenance for the two pinned checkouts, recorded once so a reader can see
#: which revision the line numbers refer to.
SOURCES = {
    "rrsi": {
        "repository": "https://github.com/google-research/rrsi",
        "commit": "e4d1a7a",
        "note": "the vendored Terminus-2 harness carries RRSI's own mechanism library",
    },
}


MOVES: tuple[Move, ...] = (
    # ------------------------------------------------------ context_mgmt ---
    Move(
        name="proactive_summarization_trigger",
        coarse="context_mgmt",
        description=(
            "Before each model call, if the free context tokens fall below a "
            "threshold, summarise the conversation so far and replace it with the "
            "summary. The mechanism is the *trigger*: a threshold on remaining "
            "space, checked every step."
        ),
        edit_shape="new hook on the loop + new config constant",
        source=f"{_TERMINUS}:185,971 `_check_proactive_summarization`",
        provenance="pinned-code",
    ),
    Move(
        name="history_summary",
        coarse="context_mgmt",
        description=(
            "Replace a span of prior turns with a model-written summary, retaining "
            "the recent turns verbatim. This is the summarisation itself, without "
            "the policy that decides when to run it."
        ),
        edit_shape="new method + a call site in the loop",
        source=f"{_TERMINUS}:755 `_summarize`",
        provenance="pinned-code",
    ),
    Move(
        name="oldest_turn_eviction",
        coarse="context_mgmt",
        description=(
            "Drop the oldest turns one at a time until the context fits, without "
            "summarising them. The simplest context policy and the natural control "
            "for summarisation: same goal, no model call."
        ),
        edit_shape="changed constant or loop branch",
        source=f"{_TERMINUS}:1245 `_run_agent_loop`",
        provenance="pinned-code",
    ),
    # ---------------------------------------------------- output_plumbing ---
    Move(
        name="output_truncation",
        coarse="output_plumbing",
        description=(
            "Truncate each tool result to a byte cap before it enters the "
            "conversation, preserving the head and marking the cut."
        ),
        edit_shape="new wrapper on tool results + a byte constant",
        source=f"{_TERMINUS}:545 `_limit_output_length`, default 10000 bytes",
        provenance="pinned-code",
    ),
    Move(
        name="output_collapse_dedupe",
        coarse="output_plumbing",
        description=(
            "Collapse repeated lines in a tool result before insertion, so that a "
            "long run of identical output costs one line rather than thousands."
        ),
        edit_shape="new wrapper on tool results",
        source=f"{_TERMINUS}:545 `_limit_output_length`; `_collapse` is named in "
            "RRSI/domains/coding/adapter.py component_signals",
        provenance="pinned-code",
    ),
    # ----------------------------------------------------------- skill -----
    Move(
        name="skill_file_autoload",
        coarse="skill",
        description=(
            "Author a SKILL.md under a skills directory and call an upload step at "
            "run start so the container has it; the model discovers it through the "
            "skills section rather than being told about it in the prompt."
        ),
        edit_shape="new resource file + a call in run()/setup()",
        source=f"{_MECHANISMS}:36 (lever 'skill')",
        provenance="pinned-code",
    ),
    # ----------------------------------------------------------- memory ----
    Move(
        name="host_side_jsonl_memory_write",
        coarse="memory",
        description=(
            "Persist a short note to a host-side append-only store, tagged, under a "
            "file lock so concurrent trials do not interleave. Entity-free content "
            "only: storing task-specific values turns the next trial into recall of "
            "an answer rather than use of a lesson."
        ),
        edit_shape="new module + a call at task end",
        source=f"{_MECHANISMS}:39 (lever 'memory'), class Memory.write at :80",
        provenance="pinned-code",
    ),
    Move(
        name="tag_matched_memory_retrieval",
        coarse="memory",
        description=(
            "Retrieve stored notes by tag or substring match and inject the top-k "
            "into the next prompt."
        ),
        edit_shape="new call during prompt assembly",
        source=f"{_MECHANISMS}:105 `Memory.read`, :125 `Memory.digest`",
        provenance="pinned-code",
    ),
    # ------------------------------------------------------ client_tool ----
    Move(
        name="host_side_tool_registry",
        coarse="client_tool",
        description=(
            "Register host-side callables the loop may invoke, and render their "
            "specifications into the tool section of the prompt. The mechanism is "
            "that the tool executes outside the container."
        ),
        edit_shape="new registry + a prompt-section addition",
        source=f"{_MECHANISMS}:136 `class ToolRegistry` (lever at :44)",
        provenance="pinned-code",
    ),
    # --------------------------------------------------------- subagent ----
    Move(
        name="bounded_subcall",
        coarse="subagent",
        description=(
            "Make one extra, tightly-briefed policy call with a token cap and no "
            "tools, and fold its output back into the main conversation."
        ),
        edit_shape="new call site in the loop",
        source=f"{_MECHANISMS}:162 `subcall`",
        provenance="pinned-code",
    ),
    # --------------------------------------------------- control_flow ------
    Move(
        name="explicit_completion_marker",
        coarse="control_flow",
        description=(
            "Require the agent to emit a specific completion signal, and treat a "
            "turn that emits it as terminal rather than waiting for the turn limit."
        ),
        edit_shape="new state flag + a branch in the loop",
        source=f"{_TERMINUS}:319,1419 `_pending_completion`",
        provenance="pinned-code",
    ),
    Move(
        name="parser_guided_action_format",
        coarse="prompt",
        description=(
            "Constrain the model to a parser-friendly action syntax and ship the "
            "matching parser, so a malformed action is recoverable rather than fatal."
        ),
        edit_shape="new prompt section + new parser module",
        source=(
            "RRSI/third_party/harbor_terminus2/terminus_json_plain_parser.py and "
            "terminus_xml_plain_parser.py (two shipped variants)"
        ),
        provenance="pinned-code",
    ),
    # ------------------------------------------------------- config --------
    Move(
        name="step_budget_cap",
        coarse="config",
        description=(
            "Cap the number of loop iterations per task; on exhaustion, force a "
            "final answer rather than terminating without one."
        ),
        edit_shape="changed constant",
        source=f"{_TERMINUS}:174 `max_turns` parameter (RRSI sets it per instance)",
        provenance="pinned-code",
    ),
    Move(
        name="per_call_token_cap",
        coarse="config",
        description=(
            "Cap the tokens of each model call, so one verbose response cannot "
            "consume the context that the remaining steps need."
        ),
        edit_shape="changed constant",
        source=f"{_MECHANISMS}:162 `subcall(max_tokens=800)`",
        provenance="pinned-code",
    ),
    # ------------------------------------------ mechanisms named by papers --
    Move(
        name="delegated_subagent",
        coarse="subagent",
        description=(
            "Hand a bounded sub-task to a separate agent instance with its own "
            "context, and return only its conclusion to the parent."
        ),
        edit_shape="new subagent configuration + a tool to invoke it",
        source="AHE ahe.txt:231-235 lists 'sub-agent configuration' as a component type",
        provenance="pinned-text",
    ),
    Move(
        name="long_term_memory_component",
        coarse="memory",
        description=(
            "Add a long-term memory component as a declared harness surface, "
            "distinct from a per-session note store: it persists across sessions "
            "and is written by the harness rather than by the agent's own tool call."
        ),
        edit_shape="new declared component + write path",
        source="AHE ahe.txt:231-235 lists 'long-term memory' as a component type",
        provenance="pinned-text",
    ),
    Move(
        name="middleware_interception",
        coarse="control_flow",
        description=(
            "Insert a middleware layer that inspects and may block or rewrite a "
            "request between the loop and the model or tool."
        ),
        edit_shape="new middleware component",
        source=(
            "AHE ahe.txt:231-235 'middleware'; CHASE bad-genius.txt:279 "
            "'constraint_level: middleware'"
        ),
        provenance="pinned-text",
    ),
    Move(
        name="tool_description_rewrite",
        coarse="prompt",
        description=(
            "Rewrite a tool's natural-language description, changing when the model "
            "chooses to use it, without changing the tool's implementation."
        ),
        edit_shape="text edit to an existing description",
        source=(
            "AHE ahe.txt:231-235 'tool description'; CHASE bad-genius.txt:279 "
            "'tool_desc'"
        ),
        provenance="pinned-text",
    ),
    Move(
        name="dedicated_context_assembly_step",
        coarse="context_mgmt",
        description=(
            "Insert an explicit assembly step that decides what is presented to the "
            "model on each call, as a component in its own right rather than as "
            "logic scattered through the loop."
        ),
        edit_shape="new component on the pre-model hook",
        source=(
            "HarnessX harnessx.txt:304-310 D2 'context assembly'; :265 the harness "
            "is C = (P, S) with P hook-indexed processors"
        ),
        provenance="pinned-text",
    ),
    Move(
        name="added_agent_tool",
        coarse="client_tool",
        description=(
            "Give the agent a new tool it did not have, implemented as part of the "
            "harness rather than by the environment."
        ),
        edit_shape="new tool implementation + registry entry",
        source=(
            "HarnessX harnessx.txt:1292 names WikiTextFetch as a tool-level fix; "
            "AHE ahe.txt:231-235 'tool implementation'"
        ),
        provenance="pinned-text",
    ),
)


def implemented_names() -> tuple[str, ...]:
    """Dictionary entries the platform's base harness actually provides.

    The roll-up below reports both partitions, because a reader comparing a
    measured response matrix against the dictionary needs to know which rows could
    have been measured at all.
    """
    return tuple(m.name for m in MOVES if m.name not in NOT_YET_IMPLEMENTED)


def revision_1() -> Dictionary:
    """The dictionary as assembled, with its counts visible."""
    return Dictionary(
        moves=list(MOVES),
        revision_note=(
            "First assembly. Sources are the RRSI checkout pinned in this "
            "repository (its vendored Terminus-2 harness plus mechanisms.py) and "
            "four full texts pinned under papers/. Six further leads are recorded "
            "in UNVERIFIED_LEADS rather than guessed at. Coarse-label coverage is "
            "uneven and that unevenness is reported, not corrected, because "
            "correcting it by inventing entries would defeat the point."
        ),
    )
