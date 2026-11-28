# 架构与代码入口

RISE 研究 harness 演化的来源与证据。一个 harness 负责在任务中调用模型和工具，proposer 根据历史生成候选修改，runner 约束修改范围、评估并决定保留或回滚。测量层分析实验设计、轨迹和结果。

```text
任务与 Harbor 评分器 → harness 执行任务 → 分数
                               ↑              ↓
候选树 ← runner 应用与回滚 ← proposer ← 可见历史
  ↓
轨迹、每次评估的任务结果 → rise 测量与报告
```

| 位置 | 职责 |
| --- | --- |
| `harness/agent.py`, `tools.py`, `parse.py` | Harbor agent 的任务循环、工具和动作解析 |
| `harness/runner/` | 编辑边界、快照、评分、接受与回滚 |
| `proposer/` | 模型生成编辑，按策略选择提供给模型的历史 |
| `src/rise/probe/` | 实验设计、任务选择、可编辑范围及可行性 |
| `src/rise/measure/` | 证据层级、收益、残差、搜索位置等测量 |
| `src/rise/moves/` | 已发表机制目录和字典表示 |
| `src/rise/report/` | 读取轨迹并输出报告 |
| `tools/` | 离线演示、校准、环境检查及 RRSI 复现材料 |

## 当前干预边界

`src/rise/probe/layers.py` 是权威的路径映射。两臂均可编辑 `harness/prompt.md`。`+GENERATOR` 臂还可编辑 `proposer/prompt.md` 和 `proposer/strategy.json`，`PRODUCT-only` 臂拒绝这些修改。Python 执行代码、policy 身份、评分、边界检查和 runner 固定。策略文件中的 `history_conditioning` 在 `adaptive` 与 `fixed_recipe` 间切换，允许研究生成过程中的历史使用。这个试验范围不代表任意 Python 代码可以安全地自修改。

runner 记录已应用与被拒绝的编辑，并在候选评分退步或评估失败时处理状态。具体判定以 `harness/runner/loop.py` 为准。Harbor 评分读取逐 trial 结果，检查任务、次数、错误与被评估提示词的摘要。执行异常和缺失分数不能当作零分。

`rise` 的测量代码保持独立，可读取 RRSI 产物的格式，但不导入被测 RRSI 实现。`rise-report` 当前提供的是 RRSI 编辑位置报告，仓库中的其他测量模块并不意味着所有测量已经接入真实实验。
