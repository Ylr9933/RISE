# 测量与研究功能

本文说明 `src/rise/measure/`、`src/rise/probe/` 和 `src/rise/report/` 如何读取数据、计算结果，以及结果能支持什么。系统架构见 [架构文档](rise_architecture.md)，真实运行与产物保存见 [运行指南](live_runs.md)。这些模块中的部分设计、阈值与内置数据仍需真实实验和原始来源核验，运行函数会返回分析结果，研究结论仍需结合实验设计审查。

## 研究问题与证据层级

RISE 关注 harness 演化中编辑位置、分数变化和候选生成过程的关系。`measure/claims.py` 将证据分为四级，`ladder()` 可导出定义与所需证据。

| 层级 | 问题 | 所需证据 |
| --- | --- | --- |
| `mutation` | 系统是否修改自身实现 | 运行记录中的 diff 与编辑范围 |
| `attribution` | 某项修改是否造成收益 | 在相同任务上移除该修改并重新评分 |
| `self_attribution` | 收益来源与系统自身可读取材料之间是什么关系 | 控制可读取材料的 withholding 对照 |
| `process` | 生成修改的过程是否改变且效率提高 | 生成器可编辑性、相关对照与提案效率轨迹 |

`claims.classify` 接收已经判定的证据，按顺序返回最高层级。`report.submission.Submission` 汇集结构、测量和证据状态，`analyse()` 返回 `Report`，包含 `placed_at`、缺失证据、结构性信息与 `caveats`。两者均依赖调用者提供的事实，检查原始运行和因果归因仍由研究者完成。

```python
from rise.report.submission import Submission, analyse

report = analyse(Submission(name="example", edits_itself=True))
print(report.render())
print(report.as_dict()["placed_at"])  # mutation
```

## 读取 RRSI 编辑记录

`rise-report` 消费 RRSI 的 `history.jsonl`。每个非空行是一个 JSON 对象，测量读取 `t`、`variant`、`edit_id`、`component`、`hypothesis`、`diff`、`delta_S` 和 `outcome`。`delta_S` 非 `null` 时该条计入已测量编辑。以下是合成数据，用于检查命令与格式。

```bash
cat > /tmp/rise-example-history.jsonl <<'JSONL'
{"t": 0, "edit_id": "example-1", "component": "prompt", "diff": "change prompt", "delta_S": 0.1, "outcome": "accepted"}
{"t": 1, "edit_id": "example-2", "component": "config", "diff": "b_min = 2", "delta_S": null, "outcome": "pending"}
JSONL
rise-report /tmp/rise-example-history.jsonl
```

报告将固定上游版本的结构性可编辑范围 `admits_search_rules` 和当前轨迹观察到的 `counts` 分别给出。编辑归为 `search_space`、`search_rules` 或 `unknown`。分类使用组件名称及 diff 中搜索参数的窄范围字符串匹配，匹配结果需要结合原始 diff 检查。`search_rule_share` 的分母是所有已测量编辑，包括 `unknown`，其中没有已测量编辑时为 `null`。`provenance` 指向 RRSI 固定提交，重新固定上游版本时应同步核对组件和参数表。

程序调用使用 `rise.measure.rule_locus.measure(records)` 或 `measure_history(path)`，返回对象的 `as_dict()` 提供与 CLI 相同的测量字段。读取器跳过空行和非对象 JSON，容忍末尾一条截断的 JSON，其他位置的非法 JSON 会报错。CLI 要求路径存在，返回 JSON 并保留输入路径作为 `source`。

## 分数、效率和多臂对照

| 功能 | 输入与接口 | 结果与解读 |
| --- | --- | --- |
| 基线余量 | `headroom.Observation(system, suite, model, baseline, evolved, source)` 列表传给 `headroom.fit()` | 拟合 `evolved - baseline` 对基线的线性关系，返回斜率、R²、区间、样本数与 caveats。`reference.read()` 额外比较置换和 completion 参考分布，样本不足或分布重叠时可以无法判定 |
| 随机基线 | 将标签和同一组 observations 传给 `nullmodel.fit_and_test(label, observations)` | 比较拟合与随机配对下的结果，置换次数由 `draws` 控制 |
| 提案效率 | `efficacy.Proposal(round_index, score, trials, accepted, ...)` 列表传给 `efficacy.analyse()` | 计算相邻得分变化除以当轮 trial 数，比较前后半段的中位数。首轮以前分数按 0 处理，至少五轮才能给出趋势签名。不同轮成本、全拒绝及短轨迹会出现在 caveats |
| 状态继承 | 全预算、继承状态、重新开始三组 `compounding.RunRecord` 传给 `compounding.analyse()` | 返回继承效果、对照效果和二者之差。运行预算、初始状态和评分集须由调用者控制并记录 |
| 编辑范围 | `discriminators.Surface` 传给 `reachability()` | 给出可编辑层允许讨论的结构性范围。`generator` 模块进一步记录是否能读取历史和改写生成过程 |
| 综合判读 | `ladder.evaluate()` 接受结构、余量、状态继承和效率结果 | 按提供的证据返回 `Verdict`，未提供的测量会限制判读 |

上述拟合结果对样本规模、分数单位、任务分布及所选对照敏感。相同任务的重复运行、评分误差、模型与预算变化都需要随结果保存。`headroom.Signature.headroom_is_sufficient` 是代码中的阈值判断，参考分布与 `caveats` 提供理解该判断所需的统计上下文。

## 文献语料和单位审计

`src/rise/measure/pairs_raw.json` 保存已发表结果的转录和来源标识。`corpus.load_corpus()` 默认选取 `pair_type == "seed_to_evolved"` 且 `evidence_tier == "primary_claim"` 的行。行中包括系统、任务集、模型、基线、演化分数、年份、来源、benchmark 与 metric。`rise-corpus` 对默认数据或指定 JSON 文件执行单位审计。

```bash
rise-corpus
rise-corpus path/to/pairs.json
```

审计从 `units.DECLARED` 中按 `source|benchmark|metric` 查找人工声明的 `percent`、`fraction` 或 `other`，缺失项为 `undeclared`。当前主语料 559 行中 554 行未声明单位，5 行为非比率指标，尚不能进行跨量纲合并推断。`corpus.run()` 仍返回带 caveat 的探索性原始拟合，单位不可比时 `headroom_explains_the_gains` 与 `temporal_prediction_holds` 返回 `None`。在补充单位前，应逐项核对原文，记录来源，并核实指标是否确实可比较。默认校准区间是暂定设计选择，当前语料无法为其边界提供定量支持。

## 任务校准与实验设计

`probe.selection.Measured(task, successes, trials, error="")` 保存单任务计数。`wilson()` 给出百分比尺度的 Wilson 区间，`select()` 根据区间将任务分为 `kept`、`too_hard`、`too_easy`、`uncertain` 和 `unmeasured`。`allocate()` 依据基线排序，将传入的可用任务分配到 held-in 和 held-out，并返回人数不足等 caveats。调用 `allocate()` 前应显式传入 `select()` 保留的任务，避免把未通过选择的可用任务纳入划分。

```python
from rise.probe.selection import Measured, allocate, select

measurements = [Measured(f"task-{i:02}", successes=50, trials=100) for i in range(30)]
selection = select(measurements)
kept = set(selection.kept)
split = allocate([m for m in measurements if m.task in kept], held_out=10)
print(selection.n_kept, split.as_dict())
```

该示例的计数为合成数据。真实校准通过 `tools/calibrate.py` 运行或重放逐任务计数，保存分割、未测量和不确定任务，再在演化前冻结任务集。相关命令及依赖见 [运行指南](live_runs.md)。

`probe.design` 定义两臂的共享条件和判断规则，`probe.power` 定义生成器缺陷对照、恢复和解释。`probe.calibration`、`sampling`、`pool`、`feasibility` 分别提供准备状态、采样形状、任务池与成本估算。它们用于设计和检查，尚需实际运行数据确认。`probe.tasks`、`mechanisms`、`invariants`、`matrix` 使用合成上下文任务和机制计算响应矩阵，`measure.axes` 分析矩阵中的相似性与有效维度，具体实现和可用机制可在相应模块及 `tests/rise/` 查看。
