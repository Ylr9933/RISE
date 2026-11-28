# RSIMem 架构

RSIMem 用有序任务研究智能体的外部记忆如何形成、被使用和改进。系统把任务执行、记忆存储、生命周期信号、反馈和实验评估组织在一起，便于比较不同记忆或更新条件。研究指南介绍问题和实验计划，本文侧重一次运行经过哪些代码，以及当前能观察到什么。

研究材料目前有两套尚待统一的表述。一套聚焦反馈的来源与粒度能否支持可靠、可归因、可泛化的记忆更新。另一套聚焦上下文与长期记忆的协同及生命周期成本。下面的组件为两者提供实验基础，论文中的最终主问题和两套表述的关系尚待确定。

## 一次运行经过什么

以 PAST-Bench 中的跨 episode 用户偏好任务为例，前面的任务出现用户偏好，后面的任务需要智能体再次使用它。

```mermaid
flowchart TD
    A[实验配置与任务序列] --> B[PAST-Bench 调度 episode]
    B --> C[Hermes 执行模型和工具调用]
    C --> D[记忆候选与写入]
    D --> E[后续 episode 读取记忆]
    E --> F[记忆进入上下文并参与任务]
    F --> G[轨迹、结果和资源用量]
    C --> H[生命周期事件与过程证据]
    D --> H
    E --> H
    F --> H
    G --> I[ledger、审计和汇总]
    H --> I
    G -. 可选反馈 .-> J[方法适配与策略更新]
    H -. 可选反馈 .-> J
    J -. 后续版本与留出验证 .-> A
```

实线描述任务和证据的主要流向，虚线表示需要按实验协议启用并验证的反馈更新。各条支路的接入程度取决于宿主、记忆系统和实验条件。

1. **准备任务与条件。** 实验入口选择任务、宿主、模型、记忆条件和输出位置。PAST-Bench 提供有序的跨 session 任务和评测，Hermes 执行智能体行为。配对实验可以比较同一任务序列中启用和关闭持久化的条件。
2. **形成并保存记忆。** 宿主执行任务并调用其记忆机制。RSIMem 的记忆契约描述记忆类型、查询、写入和后端能力，具体的记忆系统决定如何存储和检索。启用相应适配时，操作会产生生命周期事件。
3. **在后续任务中使用。** 后续 episode 从持久存储中检索或读取记忆，再由宿主将相关内容提供给模型。需要区分“存在于存储”“被检索”“进入模型上下文”和“影响了行为”，各阶段可能产生不同失败。
4. **记录和评估。** 运行产生轨迹、任务结果和资源证据。RSIMem 将可用证据整理为 ledger，并通过审计与汇总检查记录的完整性及实验条件。
5. **研究记忆更新。** 实验可以选择允许更新方法读取的反馈，生成和验证后续策略或记忆版本，再用留出任务检验效果。仅有一次任务结果或配置清单，无法证明整个更新闭环已经执行。

例如，后续任务没有遵守偏好时，结果本身不能确定偏好是否曾被写入、是否被召回、是否注入上下文，或模型是否使用了它。应结合对应阶段的事件、轨迹和对照实验判断，缺失的观测需要保留为未知。

## 组件与代码入口

| 层次 | 职责和主要入口 |
| --- | --- |
| 实验协议 | [`experiments/base_memory/`](../experiments/base_memory/) 定义基线条件，[`experiments/adamem/`](../experiments/adamem/) 定义 AdaMem 相关运行、审计与汇总，[`experiments/replicate_batch.py`](../experiments/replicate_batch.py) 管理重复运行。 |
| 任务与宿主 | [`benchmarks/past-bench/`](../benchmarks/past-bench/) 提供基准和 Hermes 代码。[`src/rsimem/benchmarks/past/`](../src/rsimem/benchmarks/past/) 负责基准适配与运行协调，[`src/rsimem/hosts/hermes/`](../src/rsimem/hosts/hermes/) 负责 Hermes 集成。仓库另有 tau2、[Claude Code](reference/claude-code.md) 和 [Codex CLI](reference/codex.md) 接入。 |
| 记忆契约与运行时 | [`src/rsimem/memory/contracts.py`](../src/rsimem/memory/contracts.py) 定义类型和接口。[`memory/runtime.py`](../src/rsimem/memory/runtime.py) 按记忆类型路由后端，并记录查询和变更等事件。 |
| 具体记忆系统 | [`src/rsimem/memory_systems/`](../src/rsimem/memory_systems/) 按系统组织实现，包括 Hermes 原生存储、静态写回和 AdaMem 适配。[`registry.py`](../src/rsimem/memory_systems/registry.py) 声明能力并构造 Hermes 原生路由。 |
| 生命周期 | [`src/rsimem/lifecycle/`](../src/rsimem/lifecycle/) 定义上下文快照、触发时机、评估信号和写回协调。控制器负责调度评估和校验信号，后续写回组件处理计划和执行。 |
| 反馈与评估 | [`memory/process_feedback.py`](../src/rsimem/memory/process_feedback.py) 定义过程事件，[`memory/evidence_planes.py`](../src/rsimem/memory/evidence_planes.py) 定义证据边界，[`src/rsimem/evaluation/`](../src/rsimem/evaluation/) 构建 ledger、审计和汇总。 |
| 命令入口 | [`src/rsimem/cli/`](../src/rsimem/cli/) 提供 ledger、audit、preflight 等命令分发。安装和运行示例见 [安装与运行](getting-started.md)。 |

依赖方向是实验协议调用 RSIMem 的能力，RSIMem 核心包提供宿主无关的契约与运行组件，具体宿主、记忆系统和基准适配在边界处接入。代码目录按记忆系统组织，语义、情景和程序性是记忆能力与路由属性。

Claude Code 通过 `UserPromptSubmit` hook 检索并提供相关记忆，Codex CLI 通过 `rsimem-codex` 包装单次 `codex exec` 调用。两者可共享本地 SQLite 语义记忆，由 `rsimem-memory` 管理。该接入提供手动写入、检索和注入，自动记忆提取、策略更新及 PAST-Bench 实验闭环仍需要相应组件接入。各宿主的配置和能力边界见其接入指南。

### 三类记忆在 Hermes 中的位置

| 类型 | 保存的内容 | Hermes 原生适配 |
| --- | --- | --- |
| 语义记忆 | 可持续使用的事实、偏好和规则 | `memories/MEMORY.md` 和 `memories/USER.md`，支持读取和变更 |
| 情景记忆 | 与具体会话或任务相关的经历 | `state.db` 中的会话记录，适配器提供检索读取 |
| 程序性记忆 | 可复用的技能、步骤和工作流 | `skills/` 目录，支持读取和变更 |

具体类型的行为仍受所选后端和实验配置约束。静态写回能力当前声明为语义记忆，Hermes 原生能力声明覆盖三类记忆。

## 生命周期与反馈

生命周期控制器接收上下文片段、任务状态和触发事件。调度器判断是否评估，评估器生成 `EvaluationSignal`，其中包含上下文保留或退出、写回动作等字段。控制器校验信号并通知观察者，写回协调及记忆后端负责后续操作。这个契约与协同草案中的共享退出信号相关，完整成本账本和跨后端的收益仍需验证。

反馈研究需要知道更新器实际能看到哪些信息。[`feedback_channels.py`](../src/rsimem/memory/feedback_channels.py) 定义了可讨论的反馈通道，[AdaMem 适配器](../src/rsimem/memory_systems/adamem/adapter.py) 当前能够提供 `terminal_outcome` 和 `trajectory`。其他通道需要接入相应生产者，适配器会拒绝无法供应的通道。旧版 `full_trajectory` 留有兼容处理，不能直接等同于新通道拆分。

代码区分运行过程、基准审计和最终评估证据。纯过程学习载荷会检查并拒绝答案、grader 和分数字段，更新实验仍需核查具体运行所使用的数据与边界。

## 当前可验证范围

- [SM01 smoke 脚本](../scripts/run_luna_smoke.sh) 运行持久化与无持久化的配对任务，并在成功后生成 `sequence_comparison.json`、`ledger.jsonl` 和 `audit.json`。它依赖实际模型服务及 Docker sandbox，执行条件见 [安装与运行](getting-started.md)。
- 生命周期契约、记忆后端、适配器和证据处理有离线测试。离线测试验证各自的行为和接口，真实任务中的更新效果需要实验数据。
- 反馈通道矩阵工具可以生成消融条件清单。实际运行、策略更新及留出验证需要实验入口和对应数据支持。
- 历史结果的部分原始产物已经找回，但存在权限造成的缺口。旧四组主表已标记作废，论文数字需要结合任务划分、协议和原始轨迹重新核验。
