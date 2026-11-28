> 历史文档，保留整理前的研究记录。文中的状态、代码路径和结果应按当时版本理解。
> 完整上下文与原始相对链接见 [整理前的版本](https://github.com/Ylr9933/RISE/blob/71310c4e68c65a21904f631b1fc31909967d03ac/docs/current_experiment_results.md)。

> ## ⛔ 2026-09-16：下方这张按 `Semantic/Episodic/Procedural/Proactive` 分组的表**已作废**
>
> 那套四组分类是**我们自己发明的**，不是基准的。基准按每个 family 声明的
> `primary_ability` 分组，只有四个 ability：`memory_ability` /
> `procedural_ability` / `proactive_information_gathering` / `update_ability`
> （`past_bench/metrics/v2_layer1.py:aggregate_by_ability`）。两套并行分类会让
> 读者分不清一个数字出自哪套。
>
> **已作出的决定（用户 2026-09-16）：有意替换这些语义，不保留旧表。** 因此：
> * `experiments/analysis/main_table.py` 已重写为**读基准的
>   `v2_ability_report.json`**，输出 method × ability 表；旧的按四组聚合的生成器
>   **已删除，不并行保留**；
> * 下方这张表的数值**从此不可再生**——它们是我们自己的度量、跑在已退役的分类上，
>   而且全部 campaign 正在基准原生协议下重跑；
> * 未定义的度量渲染为 `—` 而不是 `0`（基准在没有 family / 没有配对变体时发 `null`，
>   印成 0 等于凭空造一个测量）。
>
> 新表生成方式见下方「复现」一节；真正的数值要等主实验产出 `sequence_report`
> 之后的 `v2-report`（每族需 `sequence_comparison.json`）。

# Current Experiment Results

Status: `current formal main table`
Last updated: 2026-09-15

每个单元格为 `mean ± sample SD`，其中 SD 只在 `3` 个独立 replicate 的组内
均值之间计算，不把不同 family 的任务难度差异计入波动。对每个 replicate，先对
该列固定 task 集合的 accepted score 求均值，再对三个 replicate 均值求 mean 和
sample SD；Near/Far 分开统计。列名中的第一个数字是 family 数，第二个数字是每个
replicate 纳入的 evaluation task 数。空白条件尚未运行。

| Layer | Method | Semantic Near (7/9) | Semantic Far (7/7) | Episodic Near (3/3) | Episodic Far (3/3) | Procedural Near (10/10) | Procedural Far (10/10) | Proactive Near (6/12) | Proactive Far (6/6) | Overall Near (26/34) | Overall Far (26/26) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| L0 | AllMemoryOff | 0.3970 ± 0.0026 | 0.3943 ± 0.0000 | 0.3133 ± 0.0065 | 0.3083 ± 0.0109 | 0.3560 ± 0.0000 | 0.3560 ± 0.0000 | 0.2968 ± 0.0046 | 0.3060 ± 0.0000 | 0.3422 ± 0.0016 | 0.3493 ± 0.0013 |
| L1 | HermesNative | 0.8818 ± 0.0451 | 0.9125 ± 0.0816 | 0.5279 ± 0.0429 | 0.5093 ± 0.0506 | 0.5323 ± 0.0853 | 0.5306 ± 0.0678 | 0.6888 ± 0.0082 | 0.6896 ± 0.0177 | 0.6797 ± 0.0294 | 0.6677 ± 0.0336 |
| L1 | Mem0Static (B0) | 0.9625 ± 0.0034 | 0.9681 ± 0.0098 | 0.5607 ± 0.0646 | 0.6066 ± 0.0080 | 0.5051 ± 0.0086 | 0.5074 ± 0.0098 | 0.6888 ± 0.0082 | 0.6983 ± 0.0164 | 0.6959 ± 0.0083 | 0.6869 ± 0.0081 |
| L2 | Mem0 + AdaMem full trajectory (B2) | 0.9684 ± 0.0123 | 0.9693 ± 0.0167 | 0.5795 ± 0.0611 | 0.6063 ± 0.0147 | 0.5711 ± 0.0316 | 0.5376 ± 0.0574 | 0.6936 ± 0.0000 | 0.7077 ± 0.0000 | 0.7202 ± 0.0116 | 0.7010 ± 0.0222 |
| L2 | HermesNative + AdaMem |  |  |  |  |  |  |  |  |  |  |

Sources: `outputs/all_memory_off_formal_20260911/`,
`outputs/base_memory_formal_20260909/`, and
`outputs/adamem_mem0_full_trajectory_26family_20260912/provider_runs/validation_aggregate.json`.

## 复现（2026-09-16 起）

本表的**每一行**都由工具生成，不再手工维护。全部 4 行 × 10 列（40 个单元格）
已逐一验证与上表**精确一致**（`tests/experiments/test_main_table.py` 把上表数值冻结为
fixture，任何漂移都会失败）：

```bash
# 每个方法给一个 v2_ability_report.json（由 `past-bench v2-report <trace_dir>` 产出）
.venv/bin/python -m experiments.analysis.main_table \
    --run "NoMemory=<run_dir>/v2_ability_report.json" \
    --run "HermesNative=<run_dir>/v2_ability_report.json"
```

**复现时踩到的两个坑（都会给出错的表，已由工具 fail-closed 挡住）**：

1. **聚合文件里现成的 `near.sd` / `far.sd` 字段用的是另一种口径**（跨 family 的离散度），
   **不是**本表文档所述的口径（三个 replicate 均值的 sample SD）。直接读那些字段会得到
   错一位的 SD（如 Episodic Near 会得 `±0.0793` 而非 `±0.0065`）。**本表数值必须按
   文档口径从 per-task 分数重算。**
2. `outputs/base_memory_formal_20260909/` 里**同一族聚合有两代命名，41 个文件对应 26 个 family**
   （短 slug `ep01-…` 与长 slug `ep01-prior-case-recall-…` 并存）。裸 `glob` 会把两代
   **混算**（正是 §3.3 禁止的跨代聚合）。工具改为按 family slug 精确选取，并把忽略的
   **15 个陈旧文件**列在 `ignored_stale_aggregates` 里。

⚠️ **任务 ID 命名不规则**（`EP01_I04_eval_near` / `V2_F01_I04` / `FC02_I03b` /
`PG01_EVAL_NEAR_1` …），**距离不能从 ID 解析**。权威映射取
`all_memory_off_result_ledger.json` 的 `transfer_distance`（60 个 evaluation task），
它对其余两套来源的 **451 处 task 引用零缺失**，因此作为 join 键。
