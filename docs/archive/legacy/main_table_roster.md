# 主表方法名册（Main-Table Roster）

Status: `plan; 用户 2026-09-16 定调——消融先不跑，先把主表里各方法"自己的"设置实现出来`
Date: `2026-09-16`
依据：四份全文精读 + 依赖图实测。全部判决都可按所给定位复核。

---

## 0. 主表长什么样，它的硬约束是什么

主表 = `docs/current_experiment_results.md`，格式为 **`Layer × Method`**，
列按**记忆类别 × Near/Far** 分（Semantic / Episodic / Procedural / Proactive），
单元格是 `mean ± sample SD`（只在 3 个 replicate 的组内均值之间算 SD）。

现有 4 行 + 1 空行：

| Layer | Method | 状态 |
| --- | --- | --- |
| L0 | AllMemoryOff | ✅ 已冻结 |
| L1 | HermesNative | ✅ 已冻结 |
| L1 | Mem0Static (B0) | ✅ 已冻结 |
| L2 | Mem0 + AdaMem full trajectory (B2) | ✅ 已冻结 |
| **L2** | **HermesNative + AdaMem** | ⬜ **空（待 §7）** |

**硬约束**：主表是 **PAST-Bench 26 family** 的表。任何要进主表的方法必须能在这 26 个
family（Semantic 7 / Episodic 3 / Procedural 10 / Proactive 6）上产生 Near/Far 分数。

---

## 1. ⚠️ 决定性事实：**没有一个外部方法原生跑 PAST-Bench**

逐方法核实其官方代码的 benchmark（全部 `[V]`）：

| 方法 | 官方代码原生跑的 benchmark | 是 PAST-Bench 吗 |
| --- | --- | --- |
| AdaMem | 自建 personalized long-horizon 数据 | ❌（但我们的路线已在 PAST-Bench 上跑通） |
| **MemEvolve** | GAIA / xBench / WebWalkerQA（web agent） | ❌ |
| **EvolveMem** | LoCoMo / MemBench / LongMemEval | ❌ |
| **MemQ** | LLAB / BFCL v3 / LiveCodeBench / MMMU Pro / ERQA / GPQA | ❌ |
| **MemPro** | LoCoMo（+ 未提供的 HotpotQA） | ❌ |
| **Recuris** | τ²-Bench（Retail / Airline） | ❌ |

⇒ **每一个外部方法进主表都要写一个 PAST-Bench adapter。** 这决定了下面所有成本估算。

---

## 2. 名册与可跑性判决

| 方法 | arXiv | 更新目标 | 源码在本地 | **更新器在仓库** | 需外部二进制 | PAST adapter 成本 | 判决 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **AdaMem** | `2606.21144` | 抽取策略（参数） | ✅ | ✅ | 无 | **不需要**（已通） | ✅ **可跑，已就绪** |
| **MemEvolve** | `2512.18746` | 记忆 provider 的 **Python 源码** | ✅ | ✅ `core/auto_evolver.py` + `phases/memory_creator.py` | **无** ✅ | ⛔ 需**新增运行时接缝**（见 §3），不是"写个 adapter" | ⛔ **本轮 descope** |
| **EvolveMem** | `2605.13941` | 检索配置 θ（42 字段 dict） | ✅ | ✅ `evolution.py` | 无 | 1 个 `BenchmarkAdapter` 子类 + 1 个分支 | ⚠️ **可跑，但语义跨度大** |
| **MemQ** | `2605.08374` | 逐记忆 Q 值 | ✅ | ✅ | 无 | 需 **F4 provenance 边（缺口 B）** + 3–4k LOC | ⚠️ **本轮太贵** |
| **Recuris** | `2608.24876` | 记忆系统规格（技能/接线） | ✅ | ✅ | 待核 | 需 **缺口 D（更新过程记忆）** | ⚠️ 中 |
| **MemPro** | `2606.00619` | MCR pipeline 源码 | ✅ | ⛔ **不在仓库** | ⛔ **需要外部 `codex`** | — | ⛔ **不可能** |
| ALMA / MemCoE / Janus | ❓ | — | ❌ | ❌ | — | — | ⛔ **无任何标识符** |
| **EvolveLab 14 算子** | — | 记忆内容（**不是 RSI**） | ✅ | ✅ | 无 | 实现 `BaseMemoryProvider` | ✅ **可跑，但只能当记忆基底** |

### 2.1 两个关键区分（都会影响主表分类）

**① MemEvolve 与 MemPro 的分水岭 = 是否依赖外部编码 CLI。**
MemPro 的 select/edit/debug/evaluate 循环外包给外部 `codex` 二进制，工具只以名字存在于
论文提示词里，**仓库零实现**。MemEvolve 则**自包含**：`SWEAgentValidator` 直接
`from minisweagent.agents.interactive import InteractiveAgent`
（`MemEvolve/validators/swe_agent_validator.py:56`），而 `minisweagent` **已随仓库 vendored**；
`grep shutil.which|codex|claude` 在 `MemEvolve/` 与 `EvolveLab/` **零命中**。
⇒ **MemEvolve 能跑，MemPro 不能。**

**② EvolveLab 的 14 个 provider 不是 RSI 方法，不能占 L2 行。**
它们是**记忆架构**（检索/摄入策略），由 15 个类统一继承 `BaseMemoryProvider`
（14 个真实现 + 1 个模板，0 个桩）`[V]`。它们的 `take_in_memory` 是"从轨迹学习"，
但**不演化自己的逻辑**。放进主表只有两种合法方式：
- 作为 **L1**（静态记忆架构，与 HermesNative / Mem0Static 同层）；或
- 作为一个**独立的"多算子"附表**，而不是主表的 L2 RSI 行。

⚠️ **L0/L1/L2/L3 的语义需要先钉死**：`take_in_memory` 会写记忆，那它算 L1 还是 L2？
**这个定义问题必须先解决，否则主表分类会自相矛盾。**

---

## 3. ✅ 更正（2026-09-16 晚）：**接缝不是"不存在"，是"已画好但没接线"——适配工作就是框架工作**

我上表把 MemEvolve 的成本写成"实现一个 `BaseMemoryProvider`（3 个方法）"——**这是低估**。
核实运行时接缝后，结论要改。

**RSIMem 目前唯一的扩展点是一个文本策略钩子**：

```python
# benchmarks/past-bench/src/past_bench/runtime/adapters/hermes.py:1080-1081
agent._rsimem_native_semantic_extraction_prompt = binding.render_review_prompt()
```

而 `writer` 被硬校验为 `hermes_native_memory_tool`（`hermes.py:1038-1039`），
`semantic_writeback_mode` **只允许** `{"disabled", "static"}`，另一个值已退役
（`self_evolve.py:150-151` "legacy semantic writeback mode is retired"）。

**⇒ Agent 侧的语义记忆写入方只有两个：Hermes 原生 memory tool，或静态写回路径。
两者都不是可注入的外部 provider。** 并且：

```bash
# agent 包里没有任何记忆后端抽象
grep -rln "memory_backend\|MemoryBackend\|memory_provider\|MemoryProvider" \
    benchmarks/past-bench/agents/hermes-agent/agent      # → 空
```

**为什么这致命**：**AdaMem 能被接入，恰恰因为它的"策略"是一段文本**
（`render_review_prompt()`），正好落在提示词钩子上。
而 MemEvolve（演化 **Python 源码**）、MemQ（Q 值挂在记忆条目上）、EvolveMem（42 字段检索配置）、
Recuris（记忆系统规格）**全都需要一个代码/配置级接缝，而这个接缝不存在**。

接入 MemEvolve 的真实成本因此是：

1. 新增一种 writer 模式（`"provider"`），改 `self_evolve.py` 的校验链 + `hermes.py` 的激活逻辑；
2. 在宿主侧加钩子，把 agent 的记忆读写路由到 EvolveLab 的 `BaseMemoryProvider`；
3. MemEvolve 外层循环生成候选 provider 源码；
4. **每个候选都要在 PAST-Bench 上跑一遍评测**（全 agent loop）才能做 Pareto 选择。

### 3.0 ⚠️ 我此前的 descope 结论**是错的**（用户 2026-09-16 指出）

用户指正：「**接入其他方法的过程刚好可以把两层结构实现起来；其他暂时跑不了是因为我们
根本没尝试适配他们；第一层目前甚至只有两个 component**」。**这三点全部成立**，我错在
把"我们还没造接缝"当成了"接不了"。

核实后的第一层真实状态（`component_policy.py:296-305`）：

| component | 状态 | 依据 |
| --- | --- | --- |
| `extraction` | ✅ 可更新（两条路线） | `:297, :302` |
| `persistence` | ⚠️ mem0-flat 可更新；**hermes-native 只读** | `:298, :303` `native_persistence_policy_hook_unavailable` |
| `organization` | ⚠️ **thin**（observe / consolidate） | `:119, :294` `observation_only_policy_hook_unavailable` |
| `retrieval` | ⚠️ **thin**（observe / query / route） | `:120, :294` |
| `exposure` | ⚠️ **thin**（observe / select / render） | `:121, :294` |
| `use` | ⚠️ **thin**（observe / attribute） | `:122, :294` |

且 `component_policy.py:178` 明说 "only extraction and persistence have fixed policy contracts"。
**所以原生路线上真正可更新的 component 只有 1 个。**

**但四个 thin component 的"操作空间"与"证据字段"已经写好了**（`_THIN_COMPONENT_OPERATIONS`
与 `_THIN_EVIDENCE_FIELDS`）。把它们提升为可更新，工作量 = **契约 + capability 翻转 +
一个运行时 hook**。**这不是额外开销，这就是框架本身的实现。**

#### 3.0.1 ⭐ 由此得到正确的接入映射：**每个方法要控制哪个 component**

| 方法 | 它真正想控制的东西 | 需要把哪些 thin 提升为可更新 | 额外要建的 |
| --- | --- | --- | --- |
| AdaMem | 抽取策略（提示词） | ✅ 无（extraction 已有） | — |
| **EvolveMem** | **检索配置 θ**（42 字段 dict：k_sem/k_kw/k_str/fusion/…）+ `B_ctx`（注入多少条） | **`retrieval` + `exposure`** | — |
| **EvolveLab 的 14 个算子** | 检索 / 摄入策略 | **`retrieval` + `exposure`** | — |
| **MemQ** | 写哪些记忆（Q 值挂条目上）+ 父子边 | `persistence`（原生路线只读） | **缺口 B** provenance 边 |
| **Recuris** | 技能/接线规格 | `organization` | **缺口 D** 更新过程记忆 + layer 2 |
| **MemEvolve** | 整个 provider 源码 | 四个全都要 | provider 接缝 + layer 2 |

**⭐ 杠杆点**：**EvolveMem 与 EvolveLab 的 14 个算子需要的是同一对 component
（`retrieval` + `exposure`）。做一次，解锁 15 个方法。**

而且 `retrieval`/`exposure` 的 hook 比 `extraction` 的**更容易**：它们是**数据级**的
（一个配置 dict、一个选择决策），不像抽取那样要改 agent 行为。EvolveMem 本身就证明了
这点——它的整个"架构"就是一个 42 字段的 config dict。

**⇒ 更正后的判决：不是 descope，而是按"解锁面"排序接入。**

**⚠️ 并且这影响论文的诚实边界**：现阶段 RSIMem **只能承载提示词级的 RSI 方法**。
按我们自己的 §3.1.1 不变量，加接缝并不违规（加通道 ≠ 限制输出），**但那是工程量，不是设计问题**。

### 3.1 建议的接入顺序（按解锁面 / 单位成本）

| 序 | 建什么 | 解锁 | 为什么排这里 |
| --- | --- | --- | --- |
| **1** | `retrieval` + `exposure` 的 policy hook | **EvolveMem + EvolveLab 14 个算子** | 一次解锁 15 个方法；且是**数据级**接缝，最便宜 |
| 2 | `persistence` 在原生路线可更新 + **缺口 B provenance 边** | **MemQ** | 契约已设计好（`MemoryCreationProvenance`）；且这是 `use → persistence` 归因的必需边 |
| 3 | `organization` hook + **缺口 D `CampaignLedger`** | **Recuris** | 直接产出 layer 2 |
| 4 | provider 接缝 + 四组件全开 | **MemEvolve** | 最贵，放最后 |

**每建一个 component hook，都要按 §3.1.1 不变量复核**：加通道 ≠ 限制输出，所以不违规；
但要确认该 hook 不允许框架替方法做决定。

---

## 4. 立即能做的最高价值动作：**填补唯一的空行**

主表目前只有一行是空的：**L2 `HermesNative + AdaMem`**。而它的 CLI **已经就绪并验证过**：

```bash
# 1) 冻结 manifest（当前 revision）
.venv/bin/python -m experiments.adamem.hermes_native_formal_cli build-manifest \
    --output-root outputs/hermes_native_adamem_formal_<date>

# 2) provider-free 身份物化（已验证：156 identities，9.1 秒）
.venv/bin/python -m experiments.adamem.hermes_native_formal_cli materialize \
    --manifest <root>/formal_manifest.json --past-bin "$PWD/.venv/bin/past-bench"

# 3) 正式跑（历史同类跑墙钟 4.3h）
.venv/bin/python -m experiments.adamem.hermes_native_formal_cli run \
    --manifest <root>/formal_manifest.json --past-bin "$PWD/.venv/bin/past-bench"

# 4) 闸门契约校验（新产物必须 accepted=true、gated=0）
.venv/bin/python -m experiments.adamem.hermes_native_formal_cli verify --runs-root <root>/provider_runs

# 5) 聚合进主表
.venv/bin/python -m experiments.adamem.hermes_native_formal_cli aggregate --manifest <root>/formal_manifest.json
```

**成本 ≈ 5 小时，零 adapter 工作量，填补主表唯一的空缺。**
且 `verify` 已在旧世代上验证过会正确拒绝（78/78 gated、57 abstentions），新世代 0/0。

---

## 5. 建议的分档（按性价比，不按热度）

**第一档 — 现在就做**
1. **填补 L2 `HermesNative + AdaMem`**（5h，零新接缝）
2. **建 `retrieval` + `exposure` 的 policy hook** → **一次解锁 EvolveMem + EvolveLab 14 个算子**
   （§3.0.1 的杠杆点）。这是**性价比最高的一步**。

**第二档 — 顺序推进**
3. **`persistence` 原生可更新 + 缺口 B provenance 边** → 解锁 **MemQ**（契约已设计好）
4. **`organization` hook + 缺口 D `CampaignLedger`** → 解锁 **Recuris**，并直接产出 layer 2

**第三档 — 最贵，放最后**
5. **MemEvolve**：需要 provider 接缝 + 四组件全开

**不做（与是否适配无关，是外部条件不允许）**
6. **MemPro**（更新器不在仓库，外包给外部 `codex` 二进制）、
   **ALMA / MemCoE / Janus**（无任何标识符，可能不存在）。

---

## 6. 待用户拍板

1. **是否现在就跑 L2 空行**（5h，需 provider，已恢复）。
2. **是否把 `retrieval` + `exposure` 的 policy hook 排为下一个工作包**（§3.0.1 的杠杆点，
   一次解锁 15 个方法）。**我建议是**——这是把"适配"和"框架实现"合成一件事的地方。
3. **L0/L1/L2/L3 的判定标准**：写入记忆的方法（如 EvolveLab provider）算 L1 还是 L2？
4. ~~是否 descope 外部方法~~ —— **已撤回**（§3.0）。

---

## 7. 最终定案：10 行主表（用户 2026-09-16 拍板）

### 7.1 结构

| Layer | Method | 行数 | 状态 |
| --- | --- | ---: | --- |
| L0 | no memory（`AllMemoryOff`） | 1 | ✅ 已冻结 |
| L1 | native memory（`HermesNative`） | 1 | ✅ 已冻结 |
| L2 | **AdaMem** | 1 | ⏳ 需跑 L3（CLI 已就绪，5h） |
| L2 | **MemQ** | 1 | ⏳ 需 `persistence` 可更新 + 缺口 B |
| L2 | **Recuris** | 1 | ⏳ 需 `organization` hook + 缺口 D |
| L2 | **MemEvolve** | 1 | ⚠️ 需 provider 接缝 + 四组件全开 |
| L3 | **我们的方法** @ AdaMem | 1 | ❓ 方法内容待定（见 §7.3） |
| L3 | **我们的方法** @ MemQ | 1 | ❓ 同上 |
| L3 | **我们的方法** @ Recuris | 1 | ❓ 同上 |
| L3 | **我们的方法** @ MemEvolve | 1 | ❓ 同上 |
| | **合计** | **10** | |

不在表内：`Mem0Static` 与 `Mem0 + AdaMem`（旧 mem0 路线；按 `mem0_retirement_plan.md` 逐步退役，
但**冻结数据保留**）。

### 7.2 ⚠️ 由 10 行结构**强制推出**的架构要求

要让 L3 四行存在，**每个方法适配器必须同时暴露两个可替换槽位**：

```text
每个方法适配器 = ① 更新算子（挂到某个 component policy）
              + ② 验收决策（挂成可替换的 AcceptanceRule）
```

**② 是新的硬要求**，因为 L3 行 = "同一方法、只换验收决策"。现有方法自带的门必须能被**摘掉**：

| 方法 | 自带门 | 摘掉难度 |
| --- | --- | --- |
| AdaMem | **无门**（提了就改） | 🟢 只需加 |
| MemQ | **无门**（ΔQ 无条件 flush） | 🟢 只需加 |
| Recuris | 固定 bootstrap + `reg_cap` | 🟡 需替换 |
| MemEvolve | 无阈值配对比较 + 固定判据冒烟门 | 🟠 两处都要替换 |

⚠️ **必须在适配时就设计成可摘**，不能事后再拆——否则 L3 行做不出来。

### 7.3 ❓ L3（我们的方法）内容仍未定

按用户 2026-09-16 的指示，**L3 的形态留到 RSI 方法跑完后决定**（`docs/l3_thesis_options.md`）。
四个 L3 行现在是**空槽**。已排除的候选：`M2` 按签名校准门槛（**已被自己的回放证伪**）。
仍开放的候选：验收决策（C1，只剩 peeking 量化这个发现）／证据供给（C2，纯输入侧）／
归因（C3）／日程预算（C4）／跨 campaign 迁移（C5）／纯仪器（C6）。

### 7.4 成本分布（诚实提示）

| 方法 | 主要工作 | 量级 |
| --- | --- | --- |
| AdaMem | 无（已通） | 🟢 0 |
| MemQ | `persistence` policy + **缺口 B** provenance 边 | 🟡 中 |
| Recuris | `organization` hook + **缺口 D** `CampaignLedger` | 🟡 中 |
| **MemEvolve** | provider 接缝 + 四组件全开 + **每个候选跑一遍 PAST-Bench 评测** | 🔴 **大** |

**MemEvolve 是唯一形状不同的**：它演化**代码**，因此需要"生成候选 → 评测候选 → 选择"的外层循环，
而其他三个只需"把更新算子插进一个 component 槽位"。
**建议：前三个作为承诺集（8 行），MemEvolve 作为 reach 目标（凑满 10 行）。**
