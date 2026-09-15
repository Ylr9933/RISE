# RSIMem Documentation

Start here for current work:

1. [Current checklist](implementation_handoff_checklist.md): the only active
   execution protocol.
2. [AllMemoryOff baseline preparation](all_memory_off_baseline_20260911.md):
   current formal-control definition, frozen manifest, and execution gate.
3. [Current goal](current_goal.md): current refactor and admission objective.
4. [Current experiment results](current_experiment_results.md): frozen formal
   result ledger and interpretation boundary.
5. [Main table](main_table.md): current paper-facing table pointer.
9. [Codebase refactor checklist](codebase_refactor_checklist.md): staged
   package ownership, compatibility, and verification plan.
10. [Documentation status inventory](document_status_inventory_20260908.md):
   current, reference, historical, and generated-evidence classification.
11. [Refactor reachability audit](refactor_reachability_audit_20260911.md):
   active import and command reachability evidence.

The completed 234-run `NoMemory`/`HermesNative`/`Mem0Static` comparison is
historical. Its `NoMemory` control is now named `SemanticDisabled`: it did not
disable episodic or procedural surfaces. The active formal control is the new
`AllMemoryOff` baseline; its 26-family, 78-replicate provider-backed run is
frozen and independently aggregated.

## Status Labels

`current` documents define an active protocol or current result.
`reference` documents describe reusable runtime contracts or a fixed upstream
adapter boundary. `historical` documents retain prior experiments, attempts,
or design discussions. `generated evidence` is an immutable, dated experiment
record. A historical document is not an entrypoint for the active protocol.

## Historical Evidence

The following document families are retained under [`archive/`](archive/) so
old results remain reproducible, but they are not active experiment routes:

- `extraction_*`: earlier extraction-only feedback and optimizer work.
- `sensitivity_*`: earlier five-condition sensitivity pilots.
- `stage0*_native_*`, `stage1_*`, and
  `native_attribution_repair_protocol_v1.json`: native-attribution-repair
  infrastructure and dated evidence.
- `lifecycle_implementation_plan.md`, `current_checkpoint_20260901.md`, and
  `experiment_plan.md`: prior planning or reusable implementation reference.

The archive preserves original filenames and contents; only relative Markdown
links were adjusted for the new directory depth.

Do not infer a current conclusion from those documents without checking the
current checklist and progress summary first.
