# 架构与代码入口

RISE 研究智能体 harness 的演化过程，关注执行任务的 harness 如何变化，以及候选修改的生成过程是否能够变化。仓库包括被测 harness、生成候选的 proposer、执行受控比较的 runner，以及实验设计和测量代码。

本文描述当前实现。实验问题、对照和证据要求见 [研究协议](research_protocol.md)，安装、校准和产物保存见 [真实运行](live_runs.md)，外部 RRSI 的复现步骤见 [RRSI 设置](../../tools/rrsi/SETUP.md)。

## 仓库地图

```text
harness/             Harbor 任务 agent 和受控演化 runner
proposer/            候选修改生成与历史选择
src/rise/probe/      研究设计、任务校准、干预范围和探针
src/rise/measure/    轨迹与结果测量
src/rise/moves/      已发表机制目录及字典
src/rise/report/     命令行报告与证据汇总
tools/               检查、演示、校准和 RRSI 接入
tests/               单元测试和边界测试
```

`pyproject.toml` 将 `rise`、`harness` 和 `proposer` 打包。`harness/prompt.md`、`proposer/prompt.md`、`proposer/strategy.json` 与文献数据随包提供。Python 接口及脚本可在仓库内使用，两个已安装的报告命令为 `rise-report` 和 `rise-corpus`。

## 系统数据流

```mermaid
flowchart TD
    A[任务注册表与任务划分] --> B[HarborScorer]
    C[候选树中的 harness/prompt.md] --> B
    B --> D[Harbor 启动 HarnessAgent]
    D --> E[policy 模型与任务容器]
    E --> F[逐 trial verifier 结果]
    F --> B
    B -->|平均分与逐任务结果| G[演化 runner]
    G -->|可见文件与此前轮次| H[Proposer]
    H -->|候选文件内容| I[边界检查与写入]
    I --> C
    G -->|接受或恢复快照| C
    G --> J[Trajectory 与评分结果]
    K[RRSI history.jsonl] --> L[rise-report]
    M[文献 pairs_raw.json] --> N[rise-corpus]
```

图中的本项目演化循环与外部 RRSI 轨迹分析有各自的输入格式。`rise-report` 读取 RRSI 的 `history.jsonl`，本项目的 `Trajectory` 由 Python 接口返回。其他测量模块提供数据结构与分析函数，调用者需要准备对应的输入，并保存运行产物。

## 任务执行

Harbor 通过 `harness.agent:HarnessAgent` 加载 agent。每个任务将指令交给 agent，agent 组合候选 `harness/prompt.md` 与固定的工具描述，然后调用 policy 模型。模型返回 JSON 动作，解析后在任务容器内执行，再将输出作为下一轮观察。支持的动作是 `exec`、`read`、`write` 和 `done`。

- `harness/agent.py` 管理 Harbor 接口、模型调用、任务循环、对话裁剪、时间与步数预算、transcript 和 token 元数据。模型及端点通过 `RISE_POLICY_MODEL`、`RISE_POLICY_BASE_URL`、`RISE_POLICY_API_KEY` 配置。
- `harness/parse.py` 解析模型输出并整理工具观察。`harness/tools.py` 定义动作与参数，供模型提示词和解析器使用。
- `harness/runner/completion.py` 跟踪文件修改与之后成功执行的验证命令。发生可识别的修改后，`done` 需要相应验证记录。任务是否通过最终由 Harbor verifier 判定。
- `harness/prompt.md` 是 agent 的可编辑任务提示词。`HarborScorer` 将候选树的提示词路径传给 Harbor，agent 在元数据中记录其 SHA-256，供评分器核验。

## 候选生成和演化

`harness/runner/loop.py` 的 `run` 接受实验臂、候选树、proposer、scorer 和轮数。入口的最小离线组合可在 `tools/dry_run_loop.py` 中查看。正式组合还需要调用者提供隔离候选树、固定任务集、模型配置及结果持久化。

一轮执行按以下顺序进行。

1. `Tree.snapshot()` 保存候选树当前文件内容。runner 将属于 PRODUCT 和 GENERATOR 的文件及此前轮次记录提供给 proposer。
2. `proposer.propose.Proposer` 每轮从候选树读取生成提示词和策略，使用 `proposer/history.py` 的 `adaptive` 或 `fixed_recipe` 模式构造历史上下文，向搜索模型请求 JSON 编辑。一个编辑包含相对路径与完整文件内容。
3. `Tree.write()` 对每个路径解析真实位置并检查所属层。被拒绝的编辑及原因计入轮次记录。边界由 runner 执行，proposer 的路径列表用于提示模型。
4. 有写入时，scorer 评估候选。分数严格高于当前分数时接受，否则恢复快照。评分发生异常时也恢复快照并中止。proposer 失败时中止，缺失结果不会被填成零分。
5. 返回 `Trajectory`。每轮包含前后分数、提案和写入数量、拒绝信息、触及层及接受状态。`HarborScorer.results` 保存成功评估的逐任务分数、job 目录和提示词摘要。完整候选内容、配置与 Harbor 产物需由调用者另外保存。触及层表示发生了写入，写入内容可能与原文件相同，也可能在该轮被回滚，因此需要结合 diff 和接受状态判断是否发生有效修改。

`harness/runner/harbor_score.py` 的 `HarborScorer` 为每次评估创建独立 Harbor job，按固定任务、次数和 registry 运行。`read_job()` 检查 trial 数量、任务名、重复 trial、异常、reward 范围及提示词摘要，再计算平均值。异常、缺失或无法归因的结果会抛出 `UnreadableEvaluation`。

当次 Harbor 任务评分直接使用的是 harness 提示词。生成器的作用体现在后续提案，当前同轮评分和接受规则无法直接衡量仅修改生成器的长期效果。要进行正式的生成器改善比较，还需要设计跨后续提案的评估和归因。离线 dry run 的模拟评分器人为给生成器策略赋分，只验证程序行为。

## 干预范围

`src/rise/probe/layers.py` 定义路径与层的映射，`harness/runner/arms.py` 在写入时执行边界检查。候选路径先解析真实位置，位于候选树之外或未知层的路径会被拒绝。

| 实验臂 | 可编辑文件 |
| --- | --- |
| `PRODUCT-only` | `harness/prompt.md` |
| `+GENERATOR` | `harness/prompt.md`、`proposer/prompt.md`、`proposer/strategy.json` |

`strategy.json` 中的 `history_conditioning` 可选择 `adaptive` 或 `fixed_recipe`。proposer 校验其他既有策略参数与固定配置一致。policy 身份、可执行 Python、工具、评分、边界与接受规则由固定代码控制。`install_deficit()` 可在实验开始前将预设替换写入生成器层，用于缺陷与恢复比较。设计中的完整对照和判定条件见 [研究协议](research_protocol.md)。

## 实验设计与任务

`src/rise/probe/` 将研究设计拆为可检查的数据结构和函数。部分模块提供计划、仿真或合成探针，实际任务运行仍需外部数据、模型和执行环境。

| 模块 | 功能与入口 |
| --- | --- |
| `design.py` | 定义实验臂、固定条件与判定规则，入口为 `Design`、`Arm` 和 `Decision` |
| `instantiation.py` | 将设计绑定到计划中的任务、预算与缺陷，提供 `Instantiation` 和 `probe_plan()` |
| `layers.py` | 路径分层与实验臂的编辑权限，提供 `layer_of()`、`editable()` 和 `Layout` |
| `calibration.py`、`selection.py` | 基准分数校准、Wilson 区间筛选和 held-in/held-out 分配，入口包括 `readiness()`、`select()` 和 `allocate()` |
| `candidates.py`、`pool.py` | 比较候选任务来源和任务池规模 |
| `sampling.py`、`feasibility.py`、`power.py` | 采样分辨率、运行成本和对照实验的判读条件 |
| `tasks.py`、`mechanisms.py` | 构造上下文探针任务及用于探针的历史处理机制 |
| `invariants.py`、`matrix.py` | 测量历史保留的结构性质并构造机制响应矩阵 |
| `published_pairs.py` | 一组已发表 baseline/evolved 数据对及其来源 |

`tools/calibrate.py` 使用上述筛选逻辑，可读取已有逐任务计数或调用 Harbor。实验开始前应确认校准结果、冻结划分并保存任务来源与配置。

## 测量与报告

`src/rise/measure/` 的多数函数接受已经准备好的观测或轨迹，并返回数据类。各项结果依赖输入质量和对应实验假设，模块存在本身不构成实验结论。

| 模块 | 测量内容 |
| --- | --- |
| `rule_locus.py` | 按 RRSI 的 component 和 diff 判断编辑落在 harness 还是搜索规则，`measure_history()` 读取 JSONL |
| `claims.py`、`discriminators.py`、`generator.py`、`ladder.py`、`placement.py` | 表示不同证据主张、结构可达性和逐级判读 |
| `efficacy.py`、`compounding.py` | 分析候选生成效率轨迹与继承状态的连续运行比较 |
| `headroom.py`、`reference.py`、`nullmodel.py`、`band.py` | 分析基线余量与收益、参考分布、零模型和暂定区间 |
| `axes.py`、`prior.py` | 研究机制响应方向和候选来源等分析问题 |
| `corpus.py`、`units.py`、`convergence.py`、`step0.py` | 文献数据单位审计、探索统计及历史观察 |

`src/rise/moves/catalogue.py` 和 `dictionary.py` 管理已发表机制与字典表示。`src/rise/report/submission.py` 汇总提交证据并给出判读。`rise-report` 输出 RRSI 编辑位置的 JSON 报告，`rise-corpus` 输出内置文献数据的单位审计。当前语料有未声明单位和非比率行，相关合并定量结论需等原始来源单位核验。

## 外部 RRSI 与依赖边界

`tools/rrsi/` 保存固定版本的外部 RRSI 补丁、Terminal-Bench registry 和操作说明。外部系统运行产生轨迹后，测量层读取其文件格式。`src/rise/` 不导入外部 RRSI 代码，边界由 `tests/quality/test_rise_boundaries.py` 检查。RRSI 补丁及来源记录在 [第三方声明](../../THIRD_PARTY_NOTICES.md)。

本项目的实际运行依赖 Harbor、模型服务和容器环境。`tools/rise_readiness_probe.py` 检查部分运行条件，`tools/check_agent_contract.py` 检查 Harbor agent 接口，`tools/dry_run_loop.py` 使用确定性模拟组件验证循环。测试覆盖当前代码的行为，真实任务的实验结果需要单独运行并保存证据。
