> 历史文档，保留整理前的研究记录。文中的状态、代码路径和结果应按当时版本理解。
> 完整上下文与原始相对链接见 [整理前的版本](https://github.com/Ylr9933/RISE/blob/71310c4e68c65a21904f631b1fc31909967d03ac/docs/architecture.md)。

# RSIMem Architecture

The package is being separated into explicit ownership layers:

```text
experiments/  ->  rsimem (memory, lifecycle, hosts, benchmarks, evaluation)
```

`experiments/` contains paper protocols and runners. The active protocols are
`experiments/base_memory/`, `experiments/adamem/`, and generic
`experiments/replicate_batch*`; legacy protocol packages have been retired.
`memory/` and `lifecycle/` are host-neutral
contracts, runtime primitives, and evidence code. Concrete systems live under
`memory_systems/`, organised by memory **system**, not by memory kind:
`hermes_native/` wraps the stores a Hermes home actually has (`MEMORY.md` +
`USER.md`, the SQLite session transcript, the `skills/` tree), `static_writeback/`
is our own extraction and writeback machinery, and `adamem/` is the method under
test. `registry.py` is the capability declaration and native-registry construction
boundary. Memory kind is capability *data* (`MemorySystemCapability.memory_kinds`)
plus the backend registry's route keys -- never a directory; a per-kind directory
would make kind the organising principle again, which the project retired. `hosts/` integrates Hermes and other
execution hosts.
`benchmarks/` adapts PAST-Bench fixtures. `evaluation/` records usage, audits,
and reports without changing policy or memory state. `cli/` only parses
arguments and dispatches to application entry points.

The active package has canonical paths only; old root-level `rsimem.<module>`
imports and module CLI commands are removed rather than maintained as runtime
forwarding shims. Current paths are
`experiments.base_memory.*`, `experiments.adamem.*`, and
`experiments.replicate_batch*`. No task fixture,
provider configuration, manifest schema, or historical output is changed by
the structural migration.
