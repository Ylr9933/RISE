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
