# Benchmarks

Benchmark implementations are kept beside one another so RSIMem can version the exact runtime instrumentation used by each experiment without mixing benchmark-specific code into the LightRSI method package.

| Directory | Purpose | Upstream |
|---|---|---|
| `past-bench` | Initial long-horizon memory and persistence evaluation | <https://github.com/Gen-Verse/PAST-Bench> |
| `tau2-bench` | Second dataset: tool-agent-user interaction with a simulated user and deterministic database-state scoring | <https://github.com/sierra-research/tau2-bench> |

tau2-Bench is distributed under Apache-2.0; its `LICENSE` is kept in
`benchmarks/tau2-bench`. Its **code is vendored at a pinned commit and its 734 MB of
data is not** -- `benchmarks/tau2-bench/setup.sh` fetches the data at the pinned tag, and
`.gitignore` excludes it. This tree carries **no third-party patch**, so no row's score
depends on another method's harness features; see `benchmarks/tau2-bench/RSIMEM_MODIFICATIONS.md`.

PAST-Bench is distributed under Apache-2.0. Its original `LICENSE` and `NOTICE` files remain in `benchmarks/past-bench`. RSIMem modifications are limited to experiment integration, runtime telemetry, and accounting unless a study explicitly documents a protocol change.

A second RSI benchmark should be added as another directory under `benchmarks/`, with its own provenance and license files.
