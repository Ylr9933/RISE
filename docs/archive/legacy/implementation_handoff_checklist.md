# RSIMem Checklist

> ⚠️ **排期部分已被取代（2026-09-16）**：当前计划见 **`docs/execution_checklist_20260916.md`**
> （两条轨：跑 AdaMem + 架构完善；承诺 AdaMem / MemQ / Recuris，**暂缓 MemEvolve**）。
> **本文档以下部分仍然有效并继续被引用**：§2 框架定义、§3 输入侧契约与不变量
> （**§3.1.1 尤其重要**）、§4 战略、§5 已冻结内容、§7.1 闸门复核与恢复条件。
> **被取代的是**：§6 并行轨分工、§7.3 执行清单、§8 更远期路线。

最后更新：2026-09-15
状态：`代码与证据 substrate 已冻结；Stage 6 的 provider 正式 run 暂停（API 不可用）；`
`并行执行不需要 provider 的适配与调研（见 §6）。`

输入边界：自 2026-09-15 起，updater 只接收**纯 trajectory**（`messages` /
`tool_calls` / `visible_output`），不含 RSIMem instrumentation 与 outcome；新 B2 run
标识为 `trajectory_only`。详见 §3。

---

## 0. 这份文档怎么用

**读者**：主线实验 Agent 与审计 Agent 共用。改动前请先读 §2/§3 的规范（长期有效）
与 §0.2 的协作约定。

### 0.1 基线与验证

```bash
cd <repo>
mkdir -p .tmp_pytest
TMPDIR="$PWD/.tmp_pytest" .venv/bin/python -m pytest -q -p no:cacheprovider
rm -rf .tmp_pytest
```

| 时间 | revision | 结果 |
| --- | --- | --- |
| 2026-09-15 | `06835ad` | **`881 passed in 135.99s`** |

- `TMPDIR` 必须指到工作区内，否则 pytest 以 `No usable temporary directory` 直接失败
  （沙箱限制，不是代码问题）。
- 跑完请删掉 `.tmp_pytest/`，避免被 `git add -A` 误提交。

### 0.2 协作约定（两个 Agent 并行）

1. 改文件前先看时间戳；热区文件先登记再动手。
2. **不删除已跟踪文件**，除非在 `docs/agent_coordination.md` 的 Log 里登记。
3. 任何改动后跑一次基线；测试数变化要写明原因。
4. 冻结 artifact（`outputs/` 下既有结果）只读；失败 attempt 保留为 provenance。
5. 跨 Agent 沟通统一走 **`docs/agent_coordination.md`**（Log 只在末尾追加）。
6. 审计台账在 **`docs/refactor_audit_20260915.md`**（能力台账 + 缺陷清单）。

---

## 1. 当前状态（一屏）

**已完成并冻结**（详见 §5）
- runtime / memory surface / lifecycle hook / evidence contract 的代码重构与冻结；
- 三组静态 baseline：`AllMemoryOff`、`HermesNative`、`Mem0Static`；
- `Mem0Static (B0)` vs `Mem0 + AdaMem full trajectory (B2)` 的 26-family × 3-replicate 对照；
- Stage 4A component substrate、Stage 4B HermesNative adapter、Stage 5 legacy 退役。

**进行中**
- 输入侧契约已切到 `trajectory_only`（`f3b5703` / `06835ad`）；
- 单 logical replicate 的 attempt-resolution 机制（`2e9624e` 起）。

**阻塞**
- Stage 6 provider full run：API 当日不可用（详见 §7.1）。

**下一步优先级**
1. §6 P0：Recuris / MemQ 及候选方法的**输入边界**调研（决定 L4 能否做公平对照）；
2. §6 P2：C1–C7 缺陷修复（不需要 provider，独立于调研）；
3. §6 P1：方法接口定义（依赖 P0 结论）；
4. §7：provider 恢复后启动正式 run。

---

## 2. 规范：框架定义（长期有效，勿改）

### 2.1 memory kind 与 component 是正交的两个轴

RSIMem 不把 `semantic / episodic / procedural` 当作 RSI 的唯一优化目标分类。它们
描述 **memory kind**；RSI 真正优化的是 memory lifecycle 中的具体 **component**。
一个 component 可以作用于一个或多个 memory kind。

`semantic / episodic / procedural / profile` 由 runtime surface policy 管理；每个
component policy 必须**显式声明**它可作用的 kind 和 surface，不能通过 family 标签
隐式扩权。

### 2.2 六组件 × 三 kind 的 capability 声明

管线：

```text
component runtime / hook / evidence / static policy
    -> method-specific update operator
    -> update-or-abstain
    -> versioned policy binding
    -> N+1 validation
```

| Component | 关注的问题 | 当前状态 |
| --- | --- | --- |
| Extraction / Formation | 什么信息形成候选 memory | 可执行 contract + 静态 policy |
| Persistence / Write / Update | 如何 add / merge / overwrite / expire / delete | 可执行 contract + 静态 policy |
| Organization / Consolidation | 如何去重、摘要、索引、压缩、evict | 薄层 envelope（observation-only） |
| Retrieval / Routing | 何时检索、检索何种 source、如何排序 | 薄层 envelope |
| Exposure / Injection | 检索结果是否、何时、以何形式进入 context | 薄层 envelope |
| Use / Execution | agent 如何验证、采用或拒绝 memory | 薄层 envelope |

**后四类的薄层是"待填的方法槽"，不是冗余。** 它们必须支持统一的
`not_applicable` / fail-closed 表达；**不得把 observation adapter 伪装成可更新的
policy component**，也不得把"已有 hook 或 evidence 文件"表述为"该 component 已经有
可学习 RSI 方法"。

### 2.3 边界规则（违反即 fail-closed）

- 每个 component 执行时输出 typed、content-safe evidence，严格关联 run / episode /
  memory kind / operation / policy version / result；
- 区分 `not_triggered`、`not_applicable`、`abstained`、`rejected`、`executed`、
  `failed`——**不得把"没有日志"当作"没有操作"**；
- updater evidence boundary：禁止 hidden grader score、gold answer、future
  evaluation answer 进入 feedback payload；
- component-level outcome 只能使用 deployment-visible signal；正式效果仍由独立
  N+1 evaluation 测量；
- 依赖方向：extraction 只能产生 candidate / proposal，persistence 才产生实际
  mutation；retrieval / exposure **不得反向改写 memory**。

---

## 3. 规范：输入侧契约（2026-09-15 起生效）

这一节定义**主实验与后续所有 RSI 实验**的输入边界。它约束"方法能看到什么"，
**不约束"方法该怎么改"**。

### 3.1 只做输入侧收窄，不约束输出算子

**RSIMem 是数据层，方法是算子层。** 不得规定 patch 粒度、更新格式或要求增量——
那等于修改了方法本身，会使"方法在收窄输入后是否**自发**收窄搜索空间"这一假设无法
检验。

现存约束分三类且都正当，**保持不变**：①方法自身语义（AdaMem 的 patch 形状）；
②协议作用域（B2 只改 `semantic × extraction`、5 条 protected root rules、
extraction 只能 `FORM_CANDIDATE`）；③良构/安全（body 上限、禁 `$`、必须可编译、
必须返回 receipt id）。

#### 3.1.1 不干预输出决策（2026-09-15 增补，用户明确要求，长期有效）

**"不约束输出算子"包含一条更硬的推论：框架不得决定方法"要不要做"。** 方法的输出
决策（更新 / 弃权 / 换策略）完全归方法自己；框架只在**输入侧**收窄。

具体禁令：

> **不得用 benchmark 声明的任务元数据（`expected_persistence_signal`、`mechanism`、
> `category`、`bucket`）来决定一个 family / run 是否允许尝试更新。**

允许 / 禁止的 `not_applicable` 必须按来源区分：

| 来源 | 例子 | 判定 |
| --- | --- | --- |
| **方法自身能力注册表** | "我这个方法没有 retrieval 通道" | ✅ 正当 |
| **benchmark 声明的设计意图** | "这个 family 被设计成考察 `skill`，所以语义补丁不该动手" | ❌ **禁止** |

**依据（实测，非推断）**：Mem0+AdaMem 冻结 26-family 上，"按声明面不匹配就拒绝更新"
拦掉 39/58 次更新，净效果 **−0.0171**；更严重的是它**选中的变量与收益反相关**——
放行组（`memory`）基线已 0.849、净收益仅 **+0.0129**，跳过组基线 0.583、净收益
**+0.4803**。预测有效性的量是**基线余量**，不是声明机制面，而两者在这套 suite 上
系统性反相关。详见 `docs/lifecycle_design_v2.md` §3.7 结论 2/2′。

**该禁令已在代码中落实并加了反向回归测试**（2026-09-15）：

| 位置 | 处置 |
| --- | --- |
| `experiments/adamem/adamem_launcher.py::_declared_persistence_surfaces` | 原 `_native_semantic_extraction_applicable`（返回 bool 做闸门）→ 改为**只返回标签**，且**缺声明不再报错**（若元数据能中止运行，那本身又是一道输出侧闸门） |
| `adamem_launcher.run_trajectory` | 删除 `not_applicable` 分支；所有声明了 feedback view 的条件都真实尝试更新 |
| `run_manifest.json` | 新增 `declared_persistence_surfaces` / `declared_persistence_surfaces_complete` / `declared_surface_is_semantic_only`（**纯标签**）与 `output_decision_gate: "none"` |
| `adamem_runtime.AdaMemPolicyReceipt.not_applicable` | **删除**；outcome 词表收敛为 `{updated, no_update, static}`，并在原处留注释说明为何不得复活 |
| `hermes_native_smoke_audit` | 新增 `DECLARED_METADATA_ABSTENTION_REASON` 反向断言：一旦出现声明面弃权即 **fail-closed**，错误信息直接引用本条禁令 |

⚠️ **新增 RSI 方法时的检查项**：接入任何新方法前，先 grep 其 launch 路径是否存在
"读 benchmark 元数据 → 决定是否更新"的分支。**有 → 必须先删掉再接入。**

### 3.2 主实验输入 = 纯 trajectory

updater 只接收：

```python
{"messages": [...], "tool_calls": [...], "visible_output": [...]}
```

**不提供** RSIMem instrumentation（memory operation 记录、hook 事件、state 摘要）
与 outcome。理由：方法只应看到"它原本跑这个 task 时能看到的东西"，否则与其原始
设置不可比，且"输入收窄是否有用"会与"我们多给了信息"混淆。

实现位置：`experiments/adamem/adamem_runtime.py::build_pure_process_feedback`；
视图枚举在 `src/rsimem/memory_systems/semantic/mem0_flat/adamem_adapter.py`。
该函数对非 `TRAJECTORY_ONLY` 视图 **fail-closed**，因此新 run 不可能再被标成
`full_trajectory`。

### 3.3 两代 artifact 不得混算

| 世代 | `run_manifest.feedback_view` | 内容 | 处置 |
| --- | --- | --- | --- |
| 2026-09-15 之前（`2dec367`） | `full_trajectory` | 含 memory operation 记录 | 冻结保留，**不可与新 run 混算**，也**不能用新版 `adamem_validation_audit` 重验**（该审计已切期望值，属有意 fail-closed） |
| 2026-09-15 之后 | `trajectory_only` | 纯 trajectory | 当前协议 |

### 3.4 F0–F5：反馈粒度的正式轴（已设计，未接线）

`benchmarks/past/adapter_contracts.py:404-411` 定义了**嵌套阶梯**：

```text
F0 = {}                                                     # 无反馈
F1 = {terminal_outcome}                                     # 纯 outcome
F2 = {terminal_outcome, trajectory}                         # outcome + 原始轨迹
F3 = {terminal_outcome, trajectory, canonical_events}       # + 过程事件
F4 = {..., provenance_joins}                                # + 归因 join
F5 = {..., counterfactual_replay}
```

`FeedbackView`（`:435`）按 per-condition allowlist 校验、要求 `pure_process` 平面、
拒绝禁词；`MethodCapabilities.required_feedback`（`:289`）让方法声明可消费的档位。

**现状：生产侧零消费者**——`FeedbackCondition` / `FeedbackView` 只在
`tests/core/test_adapter_contracts.py` 中被构造；live 路径用方法私有的
`AdaMemFeedbackView`。

**⚠️ 两个必须记住的坑**：
- 主实验的"纯 trajectory、无 outcome"**不对应任何一档**（F1/F2 都以
  `terminal_outcome` 打头），统一时**不得把主实验误标为 F2**；
- `FULL_TRAJECTORY` 的历史语义不得追溯修改；新档位以**新增条件**引入，保证已冻结
  run 的 `request_digest` 仍可比。

---

## 4. 战略：与 Recuris 的关系与论文骨架

> 依据：Recuris 已 clone 到 `/mnt/20t/xubuqiang/Study/Recuris`（arXiv `2608.24876`，
> **Gen-Verse——与 PAST-Bench 同一组织**）。以下判断来自其 README 与源码，
> 已核实的部分标注了文件位置；未核实的明确标注。

### 4.1 覆盖度诚实评估（必须承认）

| 原计划卖点 | 状态 |
| --- | --- |
| "过程证据比只看分数重要" | ❌ 已被覆盖：`fingerprint.py` docstring 原文 "A run whose score moved but whose fingerprint shows zero mechanism activity is **VARIANCE, not effect**" |
| "失败要归因到具体 component" | ❌ 已被覆盖：`Results.failure_owners` + 四组件 `M=(E,W,ρ,C)` |
| "确定性 held-out 验证门" | ❌ 已被覆盖：`gates.py` paired bootstrap CI + `reg_cap` |
| "不更新权重、不改 prompt" | ❌ 相同定位 |

**结论：不能再把"统一证据/归因框架"本身当作新颖性。**

### 4.2 四件他们**结构上做不到**的事

1. **他们的证据是计数器，不是因果图。** `Fingerprint` 是 `Counter[str]` + 事件列表
   （`fingerprint.py`），回答"机制触发了几次"，不回答"哪条证据 → 被哪次使用 →
   导致哪个结果"。我们的 `operation_graph` / `use_attribution` / `opportunity` 是
   **因果边**。（附带：**MemQ 要的正是 provenance DAG，而 Recuris 只有计数器**。）

2. **他们的证据词汇表是私有的。** `ground_covered`、`write_review_bounce`、
   `oracle_blocked`、`deliverer_error` —— 只在他们 runtime 里存在，无法交给 AdaMem。
   我们的 `F0–F5` 是**方法无关**的。

3. **他们没做、也做不了"反馈通道"的消融。** 他们的消融轴是 `bare / m0 / tta`
   （有没有记忆 / 要不要更新），不是"诊断器看到了什么"。而且拿掉 fingerprint
   等于拿掉他们方法的一半。

4. **协议不同：单次 cutover vs 4 轮 × 1400 次模拟。** 我们是
   `update_budget=1` + N+1 matched 测量，做消融便宜得多；且已有 26 family × 3
   replicate 的冻结对照。

### 4.3 定位

> **Recuris 提出并验证了一种更好的记忆进化方法；RSIMem 提供测量"什么样的反馈才
> 支撑这类方法"的仪器，并把 Recuris 自己提出的假设在受控条件下做成可归因的消融。**

一句话：**RSIMem 是仪器，Recuris 是被测量的器件。** 不写"我们比 Recuris 好"，
写"我们解释它为什么有效、并量化它究竟需要多少输入"。

### 4.4 论文骨架

1. **方法无关的证据层 + 显式反馈通道阶梯 F0–F5**（含内容边界与防泄漏）；
2. **首个反馈通道的受控消融**：方法/模型/fixture 固定，只扫 F 档，
   26 family × 3 replicate；
3. **跨方法同边界对比**：AdaMem（原始 trajectory 驱动）vs 规则编辑优化器
   （策展语料驱动）vs Recuris 式结构化诊断，喂同一档位；
4. **"插桩值多少钱"**：只给 Recuris 纯轨迹（≈F2），量化其退化——
   **这是他们自己不会做的实验**；
5. **信息论视角**：哪一层信息在支撑 memory RSI。

**五条没有一条与 Recuris 重合。**

### 4.5 P0 的调研问法（不要问"能不能接"）

> **"Recuris 的诊断器能接受的最小输入是什么？把它的 harness 插桩替换成我们的
> F 档之后，它的表现如何变化？"**

已核实的输入构成（`src/recuris/metaagent/downstream.py:187-206` 的 `Results`）：
outcome 矩阵、trajectory、**mechanism fingerprint（harness 插桩）**、
failure details（来自 grader 的 `reward_info`）、failure owners、opportunity summary。

→ 因此"只给 full trajectory、让它内部结构化"**做不到**（缺料）；"直接用它自己的
结构化轨迹"则会把它的插桩一并搬来，我们的证据层失去意义。**正确做法是用 F 档显式
控制供给。**

---

## 5. 已完成并冻结（不要再动）

### 5.1 代码与架构冻结（Stage 4A）

- 六组件 taxonomy + 六 lifecycle stage 映射；component 与 kind 严格区分；
- `extraction` / `persistence` 有完整稳定 contract：policy ID/version、owner kind、
  允许 operation、输入 evidence schema、静态 decision、binding receipt、
  abstain / not-applicable；
- 其余四类有轻量 envelope：component ID、owner kind、触发 hook、evidence schema、
  capability、not-applicable / fail-closed；
- `ComponentCapability` registry 按 `component × memory kind` 声明能力；
- 统一 version lineage / policy binding / `update-or-abstain` receipt schema；
- 验证 component policy 不改变 task prompt、base model、grader、future episode 或
  未声明的 memory surface。

**定位（2026-09-15 明确）**：`ComponentRuntime` 是**作用域声明**，不是输出格式约束；
**不接入 live 方法路径**。

### 5.2 Stage 4B：HermesNative + AdaMem adapter（已完成）

- 独立 manifest / launcher / policy binding / audit，不覆盖 Mem0/AdaMem artifact；
- B2 只允许修改 `semantic × extraction`；episodic / procedural / profile /
  retrieval / exposure / task prompt / base model 保持固定；
- 每个 `family × replicate` 在 `learn` cutover 后**最多一次** update，更新或 abstain
  后固定 policy 作用于 suffix；
- 四类 representative smoke（Semantic / Episodic / Procedural / Proactive）
  均有 accepted B0/B2；EP/PC/PG 明确为 `not_applicable`，不用 semantic patch 代偿；
- 唯一遗留项"人工确认是否启动完整 26-family"已由 §7 承接。

### 5.3 Stage 5：legacy 退役（已完成）

- 删除旧 AdaMem 单-family B0/B1/B2 聚合与 smoke、screening/formal launcher、
  `adamem_adapter.py` 转发层；
- 删除 `experiments/legacy/{sensitivity,adaptive,extraction,native}` 与 `tests/legacy/`；
- 删除 `src/rsimem/cli/` legacy wrapper、对应 console script 与 legacy package 声明；
- `docs/archive/` 逐文件分类并加注 `historical / retired / not current protocol`；
- 验收：无 legacy 可执行入口；active import 不依赖 `experiments.legacy`；
  测试收集不含 legacy protocol。

### 5.4 三组静态 baseline（冻结）

| 条件 | 输出根 | 规模 |
| --- | --- | --- |
| `AllMemoryOff` | `outputs/all_memory_off_formal_20260911/` | 26 family × 3 replicate = 78 |
| `HermesNative` / `Mem0Static` | `outputs/base_memory_formal_20260909/` | 234 |

### 5.5 Mem0 + AdaMem 26-family B0/B2（冻结）

- 输出根：`outputs/adamem_mem0_full_trajectory_26family_20260912/`
- 绑定 revision：`2dec367`；aggregate：
  `provider_runs/validation_aggregate.json`
- 52 accepted batches / 26 matched audits / 156 accepted runs（B0 78 + B2 78）
- 该结果是 **`full_trajectory`** 协议产物；B2 更新率 74.36%、弃权 25.64%、
  harmful update 11.54%。**结论是"更新行为与资源开销"，不是无条件提升。**
- **由实习生按新协议重跑时，必须使用新 output root，且不得与此结果混算。**

### 5.6 正式主表

见 `docs/current_experiment_results.md`。当前四行：`AllMemoryOff` / `HermesNative`
/ `Mem0Static (B0)` / `Mem0 + AdaMem (B2)`；`HermesNative + AdaMem` 一行为空
（待 §7）。

### 5.7 范围边界（当前阶段不做）

- 不实现 episodic-specific / procedural-specific / retrieval-specific RSI 方法；
- 不实现或运行 RSIMem-enhanced feedback；
- 不重跑已冻结的 AllMemoryOff / HermesNative / Mem0Static / Mem0+AdaMem 结果；
- **不修改 `experiments/adamem/*` 的既有行为路径**（否则 L3 无法与 L2 对照）。

---

## 6. 并行轨：不需要 provider 的适配与调研（立即执行）

**共同约束**：不改 `experiments/adamem/*` 的既有行为路径；新能力以新模块/新接口
落地；如需改动冻结路径，必须先证明主实验输入 `request_digest` 逐字节不变。

### P0｜候选方法输入边界调研（最高优先）

目标不是"这篇论文讲了什么"，而是**能否在本框架下做公平对照**。每个候选按下表填写：

| 维度 | 要回答的问题 |
| --- | --- |
| target component | 六个 component 中的哪一个？ |
| target memory kind | semantic / episodic / procedural / 多个？ |
| update operator 形态 | 全量重写？增量 patch？超参/阈值？检索策略？ |
| 是否更新基座参数 | **必须为否**；若含可训练模块须单独说明 |
| **诊断/更新的输入** | **逐项列出，并标注每项是"可从原始轨迹推导"还是"必须 harness 插桩"** |
| 消费的反馈类型 | outcome 还是 process？对应 F0–F5 哪一档？ |
| 接入载体 | 需要改我们哪个 slot / artifact？还是自带独立存储？ |
| 验证方式 | 是否有 held-out / 配对验证门？能否映射到 N+1 matched 协议？ |
| 代码可得性 | 仓库、license、依赖重量、Python 版本 |
| 冻结协议下可评估性 | 能否**不改** task / fixture / model / grader，只换方法？ |
| 接入成本与风险 | 预估新增模块、需要的新 evidence、协议冲突 |

**已知候选（附已核实证据）**：

- **Recuris**（arXiv `2608.24876`，Gen-Verse）——**输入构成已核实**，见 §4.5。
  重点回答 §4.5 的问法，以及：它的 `failure_details` 来自 grader 的 `reward_info`，
  这对我们的 evidence plane 边界意味着什么。
- **MemQ**（arXiv `2605.08374`，"Integrating Q-Learning into Self-Evolving Memory
  Agents over **Provenance DAGs**"）——**重点核实**：Q-learning 是否引入可训练参数；
  它需要哪一档 provenance 证据（对应我们的 F4 与 `operation_graph`）。

- [ ] 输出候选对比表，并给出**建议接入顺序**与理由；
- [ ] 明确每个候选需要 RSIMem 提供什么（哪些 evidence、哪一档反馈）；
- [ ] **再找至少 2 个覆盖非 extraction component 的候选**，避免方法全挤在 extraction；
- [ ] 只依据公开论文与官方仓库，**不得**因"看起来相关"就断言可接入。

### P1｜方法接口定义（依赖 P0）

- [ ] 定义"一个 memory self-improvement 方法"要实现什么：target component ×
      memory kind、可写 patch space、消费的 `FeedbackCondition` 档位、
      update-or-abstain receipt、验证接口；
- [ ] 复用已有骨架（`MethodCapabilities` / `MethodUpdate` / `MethodRunIdentity`），
      从"仅测试可达"接进生产；**不需要**增加"patch 粒度"字段；
- [ ] 用 AdaMem 与 `extraction_prompt_optimizer` 两个已有实现反向验证接口是否够用。

### P2｜C 类缺陷修复（独立于 P0/P1）

| # | 位置 | 问题 |
| --- | --- | --- |
| C1 | `experiments/adamem/adamem_validation_aggregate.py:160` | `rollback_rate` 恒为 0，会被误读成"回滚机制已验证" |
| C2 | `src/rsimem/memory/adaptation_contract.py:17` | `require_extraction_prompt_artifact` 零调用 → 两代 adaptation 隔离未强制 |
| C3 | `src/rsimem/experiment_manifest.py:161` | 用 `sys.version_info` 但未 `import sys`；函数无调用者 |
| C4 | `src/rsimem/hosts/hermes/hermes_host_adapter.py:80, :761` | 死分支 `_wrap_skill_handlers`；`__module__` 身份改写 |
| C5 | `mem0_flat/{prompts,__init__}.py` | v1 prompt catalog 生产不可达（建议保留为 MemBase 契约锚点并加注） |
| C6 | `adamem_validation_aggregate.py:168-181` | 死循环 + 死变量（被 `:182` 覆盖） |
| C7 | `tests/hosts/test_hermes_integration.py:2852, :2890` | 早退 `return` 后约 63 行死测试体 |

### P3｜框架接线审计决策

对三处已知 `unwired` 逐个判定"接回 or 退役"并记录理由：

- `pure_extraction.py` 的反馈记录：生产中被写入，但**没有任何方法消费**；
- family / benchmark 平面（`extraction_projection.py` / `extraction_feedback.py`）：
  只被已休眠的优化器世代读取；
- `hermes_past_bridge.py:462-575` 的 validated-extraction 路径：**构造即不可达**。

### P4｜输入侧统一（可选，须先证明 digest 不变）

把 live 路径从 `AdaMemFeedbackView` 切到 `FeedbackCondition` F0–F5，并把
`build_pure_process_feedback` 提到中立层（三分法：`src/rsimem/memory/` 提纯通道值
→ `benchmarks/past/` 用 `FeedbackView` 校验 → 方法 adapter 包装）。

- [ ] **硬性前置**：用测试证明统一后 payload **逐字节不变**（`request_digest` 不变）。
      做不到就推迟到 §7 完成之后，作为新增档位引入。

### 并行轨验收

- [ ] P0 输出候选对比表与接入建议（≥4 个候选，覆盖非 extraction component）；
- [ ] P1 输出接口定义并通过两个已有实现的反向验证；
- [ ] P2 完成且全量测试保持通过（基线见 §0.1）；
- [ ] P3 每个 `unwired` 项有明确结论；
- [ ] P4 要么以 digest 不变的方式完成，要么明确推迟；
- [ ] 上述工作**未修改** `experiments/adamem/*` 的既有行为路径。

---

## 7. Stage 6：HermesNative + AdaMem 完整 26-family 对照（暂停）

### 7.1 暂停原因与恢复条件

**状态：blocked on provider（2026-09-15）**。当日 cheap / stable / 备用 route 与多档
retry、timeout 组合均未达 full-suite admission（HTTP 502/503、约 60s 网关 504、
usage 不完整）。**未产生任何 accepted run，失败 attempt 零配额消耗地保留。**

**恢复条件（全部满足才重启）**：
1. 目标 route 连续 5 次 preflight 全部 HTTP 200 且 usage 完整；
2. HEAD 与冻结 manifest 的 `code_revision` 一致；必要时按当时 HEAD **重新冻结
   manifest 与新的 output root**；
3. 不复用任何失败 attempt 的 artifact；
4. **⚠️ 先解决下面的「`not_applicable` 闸门复核」**。

**⚠️ 恢复前必须决定的协议问题：`not_applicable` 闸门复核**

2026-09-15 的离线实证（`docs/lifecycle_design_v2.md` §3.7，**未消耗 provider 配额**）
在冻结的 Mem0+AdaMem 78 个 B2 run 上检验了"按 family 声明面拒绝更新"这条规则：

| | 数值 |
| --- | ---: |
| 拦下的更新 | 39 / 58 |
| 拦对（有害） | 7 |
| **误杀（有益）** | **14** |
| 总体效果变化 | **−0.0170**（+0.0215 → +0.0045） |

原因是：`expected_persistence_signal` 只声明该任务**被设计成考察哪种机制**，而运行时
agent 的**所有记忆通道都开着**——所以"打在声明面之外"的补丁**确有真实影响**。

**更本质的原因（2026-09-15 复核补充）：闸门选中的变量与收益反相关。** 按声明的
持久化信号分组，效果差异是压倒性的：

| 分组 | family 数 | 基线 B0 均值 | 更新净收益 ΣΔ |
| --- | ---: | ---: | ---: |
| `memory`（闸门**放行**） | 7 | **0.849** | **+0.0129** |
| `skill`/`session_search`/`mixed`（闸门**跳过**） | 19 | **0.583** | **+0.4803** |

即闸门**保留了唯一一组"改了也没用"的 family（基线已 0.85，其中 3 个已满分），
丢弃了唯一一组"确实有用"的 family**。预测 AdaMem 是否有效的变量是**基线余量**而非
**声明的机制面**，而在这套 benchmark 上两者系统性反相关（`semantic-targeted` 块是
baseline 强项，`cross-workflow` 是长任务、baseline 只有 0.58）。
⚠️ **因此备选 3（改为"改而不拒"）优于备选 2（放宽判据）**：放宽判据只是换一个
二值切分，仍然没有使用"余量/收益校准"这个真正有信息的量。若采用备选 2，必须同时
说明为何不用余量。

**HermesNative 路线当前对 19/26 个 family 判 `not_applicable`，即在跳过它们的更新。**
按此结果，该闸门**可能在丢弃真实收益**。

**✅ 2026-09-15 已决定并已实施：采用备选 3（不干预输出决策）。** 依据不止"误杀"，
更是上面那条反相关——如采用备选 2，等于继续用一个与收益反相关的变量做二值切分。
实施细节与新增禁令见 §3.1.1。

- [x] 启动 L3 前决定：**改为「改而不拒」**——所有声明了 feedback view 的条件都真实
      尝试更新，声明的持久化面**只作为标签**记录；
- [x] 同步更新 `_native_semantic_extraction_applicable`（→ 只返回标签的
      `_declared_persistence_surfaces`）、删除 `AdaMemPolicyReceipt.not_applicable`、
      收紧 `audit_native_batch` 为**反向断言**（出现声明面弃权即 fail-closed）；
- [x] 依据与备选方案记录在 §3.1.1 / §7.1 / `docs/lifecycle_design_v2.md` §3.7；
- [ ] **重跑 `hermes_native_formal_materialization`**：现有 materialization 产物
      （`outputs/hermes_native_adamem_stable_individual_retry_smoke_20260915_06835ad_r2/`）
      仍带 `binding_source=not_applicable`，属**旧闸门世代**，不得与闸门后产物混算
      （口径同 §3.3 的两代 artifact 规则）；
- [ ] L3 启动时确认新 run 的 `run_manifest.output_decision_gate == "none"` 且 26/26
      family 都有真实 update attempt（`not_applicable` 计数必须为 **0**）。

### 7.2 已复核的两个本地参数要求

| 要求 | 依据 |
| --- | --- |
| `--past-bin` 必须传**绝对路径** | `_past_command` 把 `str(past_bin)` 直接拼进命令行，而子进程以 `cwd=past_root` 运行 → 相对路径解析失败（已发生的 `FileNotFoundError` 根因） |
| `--registry` 必须用 `benchmarks/past-bench/configs/agents.yaml`（其 `hermes:` 在 `:141`） | 历史 **740/740** 个正式 run 的 `registry_digest` 均匹配该文件；RSIMem 自带的 `configs/agents.yaml`（只有 `hermes-luna`）零匹配（已发生的 `CalledProcessError` 根因） |

### 7.3 执行清单

- [ ] 按恢复条件重新冻结 manifest 与 output root；
- [ ] 运行完整 26-family × 3-replicate provider 对照；失败 attempt 保留 provenance，
      不得混入 accepted aggregate；
- [ ] 每个 B2 run 的 `run_manifest.feedback_view` 必须为 `trajectory_only`，且 code
      revision 与冻结 manifest 一致；出现其它值 → 隔离而不是聚合；
- [ ] 每个 family 完成 B0/B2 matched audit（fixture、revision、surface policy、
      policy lineage、component target、usage complete、replicate isolation 无漂移）；
- [ ] 聚合正式结果：**以 replicate 而非 family 计算不确定性**；报告
      update / abstain / not_applicable 分布与成本；
- [ ] 读取冻结 artifact 完成 trajectory / harmful-update 审计，不改 formal aggregate。

**注意**：19/26 个 family 是 `session_search` / `skill` / `mixed`，会走
`not_applicable`；只有 SM01–SM07 这 7 个 `memory` family 会发生真实 semantic 更新。
**总体均值差异只可能来自这 7 个 family。**

### 7.4 Stage 6 验收门

- [ ] 两条件均完成 26-family × 3-replicate 的 accepted matched evidence，且结果可由
      frozen manifest 与原始 artifact 复算；
- [ ] 结论与更新覆盖范围、失败模式、成本边界一致；未把 family 波动误报为 replicate
      不确定性；
- [ ] 形成可进入 L4（RSIMem 证据层 + 第三方方法）对照的冻结 baseline revision。

---

## 8. 更远期路线

### 8.1 接入其他方法（L4）

- [ ] 按 §6 P1 的方法接口，把 P0 选出的候选逐个接入；
- [ ] 每个方法都跑同一档位，输出可比 artifact；
- [ ] 汇总不同 `method × component × memory kind` 的 failure evidence、
      update / abstain 与 harmful-update 模式。

### 8.2 输入侧统一（做分析实验前的必要前置）

- [ ] 把 live 路径切到 `FeedbackCondition` F0–F5，由
      `MethodCapabilities.required_feedback` 声明可消费档位；
- [ ] 把 `build_pure_process_feedback` 提到中立层；
- [ ] 如需 outcome 档，从 prefix trace 的 `trace_end.passed` / `failure_modes` 取，
      并映射到非禁词字段名（`_FORBIDDEN_KEYS` 禁止 `score` / `task_score` /
      `grader` 等）；
- [ ] 遵守 §3.4 的两个坑。

### 8.3 假设检验（不是实现目标）

"收窄输入之后，方法是否**自发**收窄搜索空间、从而做出更精确的 policy 修改"是
**待检验的假设**。度量必须**只读观测**方法自己的产出：

- 自变量：输入档位（F1 / F2 / F3 / F4 …），其余全部固定；
- 只读指标：policy artifact 前后变化幅度、更新引用证据的密度、是否只落在 evidence
  支持的表面上、update precision 与 harmful-update rate；
- 不得干预方法的算子。

### 8.4 信息论视角

- [ ] 量化每层反馈通道携带的可用信息量与其对更新质量的支持能力；
- [ ] 回答"什么样的数据最能支撑 memory system 做 RSI"。

---

## 9. 变更记录

| 日期 | 变更 |
| --- | --- |
| 2026-09-15 | **重写**。原因：文档累积过多（578 行、109 个勾选项），且定位发生重大变化。压缩已完成的 Stage 4A/4B/5 为 §5 的结论级摘要；保留规范（§2 框架定义、§3 输入侧契约）；**新增 §4 战略节**（与 Recuris 的覆盖度诚实评估、四件他们结构上做不到的事、定位与论文骨架、P0 调研问法）；§6 并行轨的 P0 目标从"能不能接"改为"最小输入是什么"；基线更新为 `881 passed`。未改变任何既有规范或冻结事实。 |
| 2026-09-15 | 此前（已并入本版）：输入侧契约（`trajectory_only`）；Stage 6 §3 标为暂停并写入恢复条件与两个本地参数要求；并行轨 P0–P4 建立。 |
| 2026-09-15 | 更早：Stage 4A/4B/5 完成与验收；`Mem0+AdaMem` 26-family 冻结；三组静态 baseline 冻结。 |
