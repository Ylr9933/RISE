"""Run one arm over one tau2 split, with the three slots composed at the run layer.

    TAU2_ROOT=benchmarks/tau2-bench PYTHONPATH=src \\
    TAU2_AGENT_LLM=deepseek-flash TAU2_AGENT_BASE_URL=https://api.deepseek.com \\
    TAU2_AGENT_API_KEY=... TAU2_USER_LLM=openai/gpt-5.6-terra \\
    TAU2_USER_BASE_URL=https://kuaipao.ai/v1 TAU2_USER_API_KEY=... \\
    .scratch/w10/.venv/bin/python experiments/tau2/arm_run.py \\
        --domain airline --split train --tasks 0-9 --arm off --method none --out <jsonl>

The arm decides the method, never the host or the benchmark: ``--method none`` is the
baseline, ``--method hermes-memory`` turns on hermes' own memory toolsets over a home that
outlives the episode, and anything else is a new contribution here rather than an edit to
either slot.

``--judge`` overrides tau2's NL-assertion judge, which matters for retail: its reward is
judged by ``gpt-4.1-2025-04-14``, which none of our endpoints serves, so a retail arm
cannot be scored without either an endpoint that has it or this override.  An override is
printed loudly and recorded on every row, because it changes what the reward means.

A memory arm is measured in two phases, and the point of the split is that the second one
cannot learn:

    # 1. train: the method updates from every measured episode
    arm_run.py --split train --tasks 0-29 --method outcome-lessons --state-dir S ...
    # 2. held-out: the same artifact, frozen, on cases the method has never seen
    arm_run.py --split final --tasks 0-19 --method outcome-lessons --state-dir S --no-update ...

``--split`` speaks the contract's roles, not tau2's names: ``train`` is tau2's ``train``
(74 retail / 30 airline cases) and ``final`` is tau2's ``test`` (40 / 20) -- the held-out
one.  ``validation`` is refused because tau2 ships no such split, and ``base`` is accepted
only as the training set.

Without the freeze, phase 2 keeps updating from the very cases it is being scored on, so its
score describes an artifact that is still moving.  Without the split, every score is partly
in-sample.  Every row records which phase it came from.

The pair the sweep derives is only as interesting as what the extra channel *buys*, and for
this method it buys an operator: with ``provenance_joins`` (which lessons reached which
episodes) and ``update_process_memory`` (how those episodes turned out) the method can retire
a lesson whose episodes all failed, and without them it has nothing to judge a lesson on and
does not try.  A comparison whose arms write similar lessons is therefore still a comparison
of different *operators*.

The L-axis pair has a canonical shape, and it matters that the two arms differ in exactly
one channel:

    --channels terminal_outcome,trajectory                            # L0: sees the episode
    --channels terminal_outcome,trajectory,update_process_memory      # L1: and its own history

Declaring ``update_process_memory`` is the independent variable.  Leaving ``trajectory``
out of *both* arms is a different experiment -- the updater then sees a pass or a fail and
nothing about what happened, and writes nothing, which is what two runs launched this way
did before the mistake was noticed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, "src")

from rsimem.benchmarks.tau2.adapter import Tau2BenchmarkAdapter  # noqa: E402
from rsimem.benchmarks.tau2.judge import (  # noqa: E402
    JudgeModelError,
    apply_judge_override as apply_judge_override_model,
)
from rsimem.campaign.provenance import capture_provenance, write_provenance  # noqa: E402
from rsimem.campaign.tau2_arm import (  # noqa: E402
    completed_case_ids,
    no_memory_arm,
    pending_cases,
    run_arm,
    summarize,
)
from rsimem.run_contract import BenchmarkSplit  # noqa: E402

AGENT_MODEL = os.environ.get("TAU2_AGENT_LLM", "deepseek-flash")
AGENT_BASE_URL = os.environ.get("TAU2_AGENT_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
AGENT_API_KEY = os.environ.get("TAU2_AGENT_API_KEY") or os.environ.get("OPENAI_API_KEY")
USER_MODEL = os.environ.get("TAU2_USER_LLM", "openai/gpt-5.6-terra")
USER_BASE_URL = os.environ.get("TAU2_USER_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
USER_API_KEY = os.environ.get("TAU2_USER_API_KEY") or os.environ.get("OPENAI_API_KEY")
#: Room for the user simulator to answer.  Without it the provider default applied, and on
#: retail one reply came back `finish_reason=length` with no content at all -- which tau2
#: refuses as a message, so a 264-second episode ended as an apparatus failure.
USER_MAX_TOKENS = int(os.environ.get("TAU2_USER_MAX_TOKENS", "4096"))
#: Seconds before one user-model request is abandoned.  litellm's own default is 600, and a
#: single hung request then blocks an arm for ten minutes with nothing in the log to say why
#: -- an L0/L1 arm sat at four turns for seven minutes while ten processes shared the endpoint.
#: A timeout turns that into a retry, which is what litellm already does well.
USER_TIMEOUT = float(os.environ.get("TAU2_USER_TIMEOUT", "180"))
USER_LLM_ARGS = {
    "temperature": 0.0,
    "max_tokens": USER_MAX_TOKENS,
    "timeout": USER_TIMEOUT,
}
REASONING_EFFORT = os.environ.get("TAU2_REASONING", "low")
#: Which model a memory method uses to update itself.  The same for every arm of a
#: comparison, which is why it has to be visible rather than assumed.
UPDATER_MODEL = os.environ.get("TAU2_UPDATER_LLM", AGENT_MODEL)
UPDATER_REASONING = os.environ.get("TAU2_UPDATER_REASONING", "none")
JUDGE_OVERRIDE = os.environ.get("TAU2_JUDGE_LLM") or None

try:
    from tau2.config import DEFAULT_LLM_NL_ASSERTIONS as TAU2_JUDGE_MODEL
except Exception:  # tau2 lives in its own venv
    TAU2_JUDGE_MODEL = "unavailable"


def apply_judge_override() -> str:
    """Point tau2's judge at ``TAU2_JUDGE_LLM``, or leave tau2's own default in place."""

    try:
        return apply_judge_override_model(JUDGE_OVERRIDE, default=TAU2_JUDGE_MODEL)
    except JudgeModelError as error:
        raise SystemExit(f"TAU2_JUDGE_LLM: {error}") from error


def parse_tasks(spec: str, total: int) -> list[int]:
    """``"all"``, ``"0-9"``, ``"3"`` or ``"0,2,4"``.

    ``all`` exists because a borrowed selection decides its own size -- eleven tasks in
    one role and ten in another -- and writing a range that happens to cover it is a
    silent way to run a subset of an experiment.
    """

    if spec.strip().lower() == "all":
        return list(range(total))
    if "-" in spec:
        start, end = spec.split("-", 1)
        indices = list(range(int(start), int(end) + 1))
    else:
        indices = [int(part) for part in spec.split(",") if part.strip()]
    for index in indices:
        if not 0 <= index < total:
            raise SystemExit(f"task index {index} is outside 0..{total - 1}")
    return indices


def build_method(
    name: str,
    state_dir: Path,
    channels: str,
    arm_name: str = "arm",
    *,
    v1_options: dict | None = None,
):
    """The one place an arm's method is chosen -- by the run layer, not by a slot.

    ``doc-routes`` is the retrieval-targeted one: instead of prose about what to do, it keeps
    which part of the corpus a kind of request needed, learned from the searches past episodes
    ran.

    ``outcome-lessons`` is the v0 L-axis method: it keeps a list of prose lessons and updates
    them from episode outcomes.

    ``rsimem-v1`` is RSIMem v1 (Failure-Attributed Multi-Surface Memory Evolution): lifecycle
    failure diagnosis, structured typed cards, trigger-gated hybrid retrieval + selective tool
    prefetch, semantic consolidation, 3-check pre-commit replay verification, and Beta-credit
    retirement.
    """

    if name == "none":
        return no_memory_arm()
    if name == "hermes-memory":
        from rsimem.hosts.hermes.hermes_tau2_host import memory_contribution

        return memory_contribution()
    if name in {"doc-routes", "doc-routes-act", "doc-routes-shuffled"}:
        from rsimem.evaluation.ledger import MemoryLedgerObserver
        from rsimem.memory_systems.doc_routes import doc_route_contribution

        def route_observer(case_id: str):
            return MemoryLedgerObserver(
                run_id=f"{arm_name}",
                variant=arm_name,
                trace_id=case_id,
                episode_id=case_id,
                session_id=case_id,
                task_id=case_id,
                stage="tau2",
                execution_mode="arm",
                output_path=state_dir / "ledger" / f"{case_id}.jsonl",
            )

        return doc_route_contribution(
            state_dir=state_dir / "routes",
            observer_factory=route_observer,
            # Only these two act through the tool; plain `doc-routes` advises in the
            # conversation, which is the arm that measured flat.
            act_through_tools=name in {"doc-routes-act", "doc-routes-shuffled"},
            mismatch=name == "doc-routes-shuffled",
        )

    if name == "outcome-lessons":
        from rsimem.evaluation.ledger import MemoryLedgerObserver
        from rsimem.memory_systems.outcome_lessons import outcome_lesson_contribution
        from rsimem.memory_systems.outcome_lessons.updater import HttpLessonWriter

        declared = tuple(part.strip() for part in channels.split(",") if part.strip())

        def observer_factory(case_id: str):
            """One ledger file per episode, as the PAST path does per attempt.

            The observer truncates its file on construction, which is deliberate there and
            is why this cannot share one file across cases.
            """

            return MemoryLedgerObserver(
                run_id=f"{arm_name}",
                variant=arm_name,
                trace_id=case_id,
                episode_id=case_id,
                session_id=case_id,
                task_id=case_id,
                stage="tau2",
                execution_mode="arm",
                output_path=state_dir / "ledger" / f"{case_id}.jsonl",
            )

        return outcome_lesson_contribution(
            state_dir=state_dir / "lessons",
            writer=HttpLessonWriter(
                base_url=AGENT_BASE_URL or "",
                api_key=AGENT_API_KEY or "",
                model=UPDATER_MODEL,
                reasoning_effort=None if UPDATER_REASONING == "off" else UPDATER_REASONING,
            ),
            channels=declared,
            observer_factory=observer_factory,
        )

    if name == "rsimem-v1":
        from rsimem.evaluation.ledger import MemoryLedgerObserver
        from rsimem.memory_systems.rsimem_v1 import (
            DEFAULT_V1_CHANNELS,
            HeuristicCardCompiler,
            HttpCardCompiler,
            HttpEmbeddingClient,
            RSIMemV1Config,
            V1AblationConfig,
            rsimem_v1_contribution,
        )

        opts = dict(v1_options or {})
        raw_channels = tuple(part.strip() for part in channels.split(",") if part.strip())
        v1_channels = (
            DEFAULT_V1_CHANNELS
            if (not raw_channels or opts.get("default_channels"))
            else raw_channels
        )
        ablation = V1AblationConfig(
            enable_diagnosis=not bool(opts.get("no_diagnosis", False)),
            structured_cards=not bool(opts.get("prose_only", False)),
            enable_gating=not bool(opts.get("no_gating", False)),
            enable_consolidation=not bool(opts.get("no_consolidation", False)),
            enable_verify_gate=not bool(opts.get("no_verify", False)),
            enable_credit_retirement=not bool(opts.get("no_retire", False)),
            enable_tool_prefetch=not bool(opts.get("no_prefetch", False)),
            enable_card_tags=not bool(opts.get("no_card_tags", False)),
            enable_neg_trigger=not bool(opts.get("no_neg_trigger", False)),
            enable_link_expansion=not bool(opts.get("no_links", False)),
            enable_pre_action_guard=not bool(opts.get("no_guard", False)),
            enable_llm_rerank=bool(opts.get("llm_rerank", False)),
        )
        v1_config = RSIMemV1Config(
            channels=v1_channels,
            ablation=ablation,
            min_inject_score=float(opts.get("min_score", 0.24)),
        )
        if opts.get("heuristic_compiler"):
            compiler = HeuristicCardCompiler()
        else:
            compiler = HttpCardCompiler(
                base_url=AGENT_BASE_URL or "",
                api_key=AGENT_API_KEY or "",
                model=UPDATER_MODEL,
                reasoning_effort=None if UPDATER_REASONING == "off" else UPDATER_REASONING,
            )
        embedder = None
        emb_model = opts.get("embedding_model") or os.environ.get("RSIMEM_EMBEDDING_MODEL")
        if emb_model:
            embedder = HttpEmbeddingClient(
                base_url=opts.get("embedding_base_url") or os.environ.get("RSIMEM_EMBEDDING_BASE_URL") or (AGENT_BASE_URL or ""),
                api_key=opts.get("embedding_api_key") or os.environ.get("RSIMEM_EMBEDDING_API_KEY") or (AGENT_API_KEY or ""),
                model=str(emb_model),
            )

        def v1_observer_factory(case_id: str):
            return MemoryLedgerObserver(
                run_id=f"{arm_name}",
                variant=arm_name,
                trace_id=case_id,
                episode_id=case_id,
                session_id=case_id,
                task_id=case_id,
                stage="tau2",
                execution_mode="arm",
                output_path=state_dir / "ledger" / f"{case_id}.jsonl",
            )

        return rsimem_v1_contribution(
            state_dir=state_dir / "rsimem_v1",
            compiler=compiler,
            config=v1_config,
            embedder=embedder,
            observer_factory=v1_observer_factory,
        )
    raise SystemExit(f"unknown method {name!r}; add it to build_method in the run layer")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", default="airline")
    parser.add_argument(
        "--task-ids",
        default=None,
        help="measure exactly these task IDs (comma separated), e.g. the tasks a headroom "
             "check found hard.  Takes the place of --selection",
    )
    parser.add_argument(
        "--selection",
        default=None,
        help="a frozen task selection written by another campaign (JSON with 'train' and "
             "'dev' keys); 'train' becomes the learning phase and 'dev' the frozen one.  "
             "Not tau2's own split -- see experiments/tau2/splits/README.md",
    )
    parser.add_argument("--split", default="train", choices=[s.value for s in BenchmarkSplit] + ["base"])
    parser.add_argument("--arm", default="off")
    parser.add_argument("--method", default="none")
    parser.add_argument(
        "--channels",
        default="terminal_outcome",
        help="feedback channels the method's updater may see, comma separated "
             "(the L-axis switch; see rsimem.memory.feedback_channels)",
    )
    parser.add_argument("--tasks", default="all", help="'all', '0-9', '3' or '0,2,4'")
    parser.add_argument("--out", required=True)
    parser.add_argument("--state-dir", default=None)
    parser.add_argument(
        "--save-trajectories",
        action="store_true",
        help="store each finished episode (content-bearing) under the state directory so it "
             "can be scored again -- after a judge outage, or with a different judge",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="skip cases already present in --out and append the rest; a retail arm is "
             "hours of wall-clock and starting over wastes them",
    )
    parser.add_argument(
        "--no-update",
        action="store_true",
        help="frozen phase: inject from the artifact, do not update it.  A held-out "
             "measurement is train with the same --state-dir, then this.",
    )
    parser.add_argument(
        "--retrieval-config",
        default=os.environ.get("TAU2_RETRIEVAL_CONFIG") or None,
        help="how a knowledge domain exposes its corpus (banking_knowledge).  Use tau2's own "
             "variants; the offline ones are no_knowledge, full_kb, golden_retrieval, bm25, "
             "bm25_grep, grep_only -- anything with embeddings or a shell needs keys or a "
             "sandbox this campaign does not have.  'golden_retrieval' hands the task its "
             "required documents and is the oracle ceiling; 'no_knowledge' is the floor",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        # tau2's own runner defaults to 100.  A lower cap is an apparatus-imposed failure:
        # the telecom smoke episode ended as ``max_steps`` with reward 0.0 at 60, which would
        # have entered a headroom table as "the agent cannot do this task" when what it
        # actually ran out of was budget we chose.  Retail episodes end by themselves at
        # 13-31 steps, so this changes nothing there.
        default=100,
        help="step budget for one episode; tau2's own default is 100",
    )
    parser.add_argument("--max-iterations", type=int, default=20)
    parser.add_argument("--v1-no-diagnosis", action="store_true", help="RSIMem v1 ablation: disable M1 failure diagnosis & surface routing")
    parser.add_argument("--v1-prose-only", action="store_true", help="RSIMem v1 ablation: disable M2 structured cards (prose-only)")
    parser.add_argument("--v1-no-gating", action="store_true", help="RSIMem v1 ablation: disable M3 threshold gating & diversity dedup")
    parser.add_argument("--v1-no-consolidation", action="store_true", help="RSIMem v1 ablation: disable M4a merge/supersede/dedup")
    parser.add_argument("--v1-no-verify", action="store_true", help="RSIMem v1 ablation: disable M4b pre-commit replay verification gate")
    parser.add_argument("--v1-no-retire", action="store_true", help="RSIMem v1 ablation: disable Beta-credit automatic retirement")
    parser.add_argument("--v1-no-prefetch", action="store_true", help="RSIMem v1 ablation: disable high-confidence KB prefetch hints")
    parser.add_argument("--v1-no-card-tags", action="store_true", help="RSIMem v1 ablation: disable ACE per-card helpful/harmful/neutral tagging")
    parser.add_argument("--v1-no-neg-trigger", action="store_true", help="RSIMem v1 ablation: disable ReasoningBank negative-trigger suppression")
    parser.add_argument("--v1-no-links", action="store_true", help="RSIMem v1 ablation: disable A-MEM 1-hop neighbor link expansion")
    parser.add_argument("--v1-no-guard", action="store_true", help="RSIMem v1 ablation: disable lightweight pre-action boundary guard")
    parser.add_argument("--v1-llm-rerank", action="store_true", help="RSIMem v1 option: enable zero-embedding LLM catalog selector using same base model")
    parser.add_argument("--v1-min-score", type=float, default=0.24, help="RSIMem v1 minimum hybrid retrieval score for injection")
    parser.add_argument("--v1-embedding-model", default=None, help="Optional OpenAI-compatible embedding model for RSIMem v1")
    parser.add_argument("--v1-heuristic-compiler", action="store_true", help="Use deterministic zero-LLM compiler for RSIMem v1")
    args = parser.parse_args()

    from rsimem.hosts.hermes.hermes_tau2_host import build_hermes_host

    judge = apply_judge_override()
    root = Path(os.environ.get("TAU2_ROOT", "benchmarks/tau2-bench"))
    if args.task_ids and args.selection:
        raise SystemExit("--task-ids and --selection are two ways to choose the same thing")
    selection = None
    selection_digest = None
    if args.task_ids:
        from rsimem.benchmarks.tau2.adapter import Tau2BenchmarkAdapter as _Adapter

        ids = tuple(part.strip() for part in args.task_ids.split(",") if part.strip())
        if not ids:
            raise SystemExit("--task-ids needs at least one ID")
        # Resolved as an explicit selection for the phase being run, so the case list is
        # exactly what was asked for rather than a subset of some file's roles.
        selection = {BenchmarkSplit(args.split): ids}
    if args.selection:
        from rsimem.benchmarks.tau2.adapter import load_selection

        selection_path = Path(args.selection)
        selection = load_selection(
            selection_path,
            roles={"train": BenchmarkSplit.TRAIN, "dev": BenchmarkSplit.FINAL},
        )
        import hashlib

        selection_digest = hashlib.sha256(selection_path.read_bytes()).hexdigest()
    adapter = Tau2BenchmarkAdapter(
        root,
        args.domain,
        selection=selection,
        max_turns=args.max_steps,
        retrieval_variant=args.retrieval_config,
    )

    # ``base`` is not a contract role; a run that wants it must say so through train.
    split = BenchmarkSplit(args.split) if args.split != "base" else BenchmarkSplit.TRAIN
    all_cases = adapter.enumerate_cases(split)
    indices = parse_tasks(args.tasks, len(all_cases))
    cases = [all_cases[index] for index in indices]
    all_cases = list(cases)

    state_dir = Path(args.state_dir or f".scratch/arms/{args.arm}")
    state_dir.mkdir(parents=True, exist_ok=True)
    v1_options = {
        "default_channels": args.method == "rsimem-v1" and args.channels == "terminal_outcome",
        "no_diagnosis": args.v1_no_diagnosis,
        "prose_only": args.v1_prose_only,
        "no_gating": args.v1_no_gating,
        "no_consolidation": args.v1_no_consolidation,
        "no_verify": args.v1_no_verify,
        "no_retire": args.v1_no_retire,
        "no_prefetch": args.v1_no_prefetch,
        "no_card_tags": args.v1_no_card_tags,
        "no_neg_trigger": args.v1_no_neg_trigger,
        "no_links": args.v1_no_links,
        "no_guard": args.v1_no_guard,
        "llm_rerank": args.v1_llm_rerank,
        "min_score": args.v1_min_score,
        "embedding_model": args.v1_embedding_model,
        "heuristic_compiler": args.v1_heuristic_compiler,
    }
    method = build_method(args.method, state_dir, args.channels, args.arm, v1_options=v1_options)

    strategy = {
        "method": method.method_id,
        "agent_model": AGENT_MODEL,
        "agent_endpoint": AGENT_BASE_URL or "default",
        "user_model": USER_MODEL,
        "user_endpoint": USER_BASE_URL or "default",
        "judge_model": judge,
        "reasoning_effort": REASONING_EFFORT,
        "updater_model": UPDATER_MODEL,
        # Interpreted by the benchmark, opaque to the run layer.
        "user_llm": USER_MODEL,
    }
    host = build_hermes_host(
        base_url=AGENT_BASE_URL,
        api_key=AGENT_API_KEY,
        model=AGENT_MODEL,
        max_iterations=args.max_iterations,
        reasoning_config={"effort": REASONING_EFFORT},
        user_base_url=USER_BASE_URL,
        user_api_key=USER_API_KEY,
    )

    if selection_digest:
        print(f"  selection={args.selection} sha256={selection_digest[:12]} (not tau2's split)")
    if args.task_ids:
        print(f"  task-ids={args.task_ids} (explicit, not a split)")
    print(
        f"arm={args.arm} method={method.method_id} domain={args.domain} split={split.value}\n"
        f"  agent={AGENT_MODEL} @ {AGENT_BASE_URL}\n"
        f"  user ={USER_MODEL} @ {USER_BASE_URL}\n"
        f"  judge={judge}{' (OVERRIDDEN)' if JUDGE_OVERRIDE else ''}\n"
        f"  updater={UPDATER_MODEL} (reasoning={UPDATER_REASONING})\n"
        f"  method={method.method_id}   phase="
        f"{'frozen (no update)' if args.no_update else 'learning'}\n"
        f"  cases={len(cases)}   state={state_dir}",
        flush=True,
    )

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    requested = len(cases)
    if args.resume:
        done = completed_case_ids(out)
        cases = pending_cases(cases, done)
        print(
            f"  resume: {requested - len(cases)} of {requested} cases already recorded, "
            f"{len(cases)} to run",
            flush=True,
        )
        if not cases:
            print("nothing to do", flush=True)
            return 0

    # Written before the first episode, not after the last: a run that dies halfway still
    # has to say what it was made of, and the file a reader finds first should be the one
    # that places the results beside it.
    provenance = capture_provenance(
        repo_root=Path.cwd(),
        tau2_root=root,
        configuration={
            "arm": args.arm,
            "method": method.method_id,
            "channels": sorted(str(part).strip() for part in args.channels.split(",") if part.strip()),
            "domain": args.domain,
            "split": split.value,
            "cases": [case.case_id for case in all_cases],
            "learning": not args.no_update,
            "agent": {"model": AGENT_MODEL, "endpoint": AGENT_BASE_URL, "reasoning": REASONING_EFFORT},
            "user": {"model": USER_MODEL, "endpoint": USER_BASE_URL, "llm_args": dict(USER_LLM_ARGS)},
            "updater": {"model": UPDATER_MODEL, "reasoning": UPDATER_REASONING},
            "judge": {"model": judge, "overridden": bool(JUDGE_OVERRIDE)},
            "selection": (
                {
                    "file": args.selection,
                    "sha256": selection_digest,
                    "note": "borrowed task selection, not tau2's own split",
                }
                if selection_digest
                else ({"task_ids": args.task_ids, "note": "explicit task list"} if args.task_ids else None)
            ),
            "max_steps": args.max_steps,
            "retrieval_config": args.retrieval_config,
            "state_dir": str(state_dir),
        },
    )
    provenance_path = out.with_suffix(out.suffix + ".provenance.json")
    if provenance_path.is_file():
        # A resumption must not overwrite the record of what the run originally was; it
        # happened later, possibly on a different revision, and that is exactly the kind of
        # thing a provenance file exists to keep.
        previous = json.loads(provenance_path.read_text(encoding="utf-8"))
        resumptions = list(previous.get("resumptions") or [])
        resumptions.append(
            {
                "at": provenance["capturedAt"],
                "revision": provenance["git"]["revision"],
                "requestedCases": requested,
                "remainingCases": len(cases),
            }
        )
        previous["resumptions"] = resumptions
        provenance = previous
    write_provenance(provenance_path, provenance)
    revision = (provenance["git"]["revision"] or "unknown")[:12]
    print(
        f"  provenance: revision={revision} "
        f"clean={provenance['git']['workingTreeClean']} "
        f"-> {out.name}.provenance.json",
        flush=True,
    )

    handle = out.open("a" if args.resume else "w", encoding="utf-8")

    def record_and_report(record) -> None:
        handle.write(json.dumps(record.to_json(), ensure_ascii=True) + "\n")
        handle.flush()
        flag = "ok" if record.measured else "FAILED"
        print(
            f"[{record.case_id.split('.')[-1][:8]}] {record.termination:<14} "
            f"reward={record.reward} db={record.db_match} tools={record.tool_calls:>2} "
            f"{record.wall_seconds:>6.1f}s {flag}"
            + (f"  {record.harness_error or record.score_error}" if not record.measured else "")
            # Loud only when it happened: a retried user turn is apparatus telemetry, and a
            # silent one is how a benchmark's flakiness becomes an unexplained arm difference.
            + (f"  user_retries={record.user_retries}" if record.user_retries else ""),
            flush=True,
        )

    try:
        records = run_arm(
            arm=args.arm,
            benchmark=adapter,
            cases=cases,
            host=host,
            method=method,
            state_dir=state_dir,
            split=split,
            strategy=strategy,
            max_steps=args.max_steps,
            learn=not args.no_update,
            options={"user_llm": USER_MODEL, "user_llm_args": dict(USER_LLM_ARGS)},
            trajectory_dir=(state_dir / "trajectories") if args.save_trajectories else None,
            on_record=record_and_report,
        )
    finally:
        handle.close()

    summary = summarize(args.arm, records)
    print(f"\n{json.dumps(summary.to_json(), indent=2)}")
    print(f"records = {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
