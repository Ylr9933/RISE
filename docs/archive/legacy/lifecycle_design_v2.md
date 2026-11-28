# RSIMem Lifecycle Design v2

Status: `design proposal; supersedes the component claims in v1`
Date: `2026-09-15`
依据：RSIMem 仓库代码审计 + Recuris 源码（`/mnt/20t/xubuqiang/Study/Recuris`）+
7 个 memory self-improvement 方法的调研。

**证据等级标注**（贯穿全文）：
- `[V]` verified — 从本仓库或 Recuris 源码直接读到；
- `[A]` abstract/README only — 来自论文摘要或官方 README，未读全文；
- `[S]` secondary — 机器生成摘要或二手笔记，**不可单独作为设计依据**。

---

## 0. 为什么要 v2

v1 的六组件（extraction / persistence / organization / retrieval / exposure / use）
**被文献验证为正确的分解**：文献自己的原子操作分类（Du et al., arXiv `2505.00675`：
Consolidation / Updating / Indexing / Forgetting / Retrieval / Compression）**全部是
v1 六组件的子集** `[A]`。v1 比文献更宽。

但 v2 必须解决四类问题：

1. **本仓库内部三套词汇表互不对齐** `[V]`
   （详见 §2.1，这是最先要修的）；
2. **缺一个层级**：7 个方法里 4 个的主贡献是"改记忆系统规格本身" `[A]`；
3. **缺一条跨阶段 lineage 边**：MemQ 的核心机制 `[A]`；
4. **两条既有不变量过严或过窄** `[V]`。

---

## 1. 总体结构：两层 + 三正交轴

```text
层 2 · campaign lifecycle（跨轮，更新记忆系统）
  ├─ 失败归属 → 决定"能不能 patch、patch 哪个 component"
  ├─ 每组件封闭动作空间
  ├─ 跨组件依赖校验
  ├─ 已尝试 patch 的封禁（update-process memory）
  └─ 跨轮重注证据（review / lessons / ledger tail / regression suspects）

层 1 · runtime lifecycle（每 task 内，操作记忆内容）
  └─ 六组件：extraction / persistence / organization / retrieval / exposure / use
```

**三条正交轴**（这是 v2 的核心澄清）：

| 轴 | 取值 | 回答的问题 |
| --- | --- | --- |
| **Component** | 六组件 | **做什么操作** |
| **Event / Hook** | turn / task / episode 边界事件 | **什么时候触发** |
| **Binding** | `(component-strategy, event)` 对 | **哪个策略绑在哪个事件上** |

**关键决定：`trigger` 不是 component，而是 Binding 的一个维度。** 依据：Recuris 的
每个 deliverer/checker 通过 `at:` 绑定到事件（`skillmemory.py:126-130`）`[V]`，
且其 `TRIGGER_EVENTS` 是全部事件的真子集（8 个事件里只有 4 个可绑定）
`[V]`（`plan_schema.py:36-38`）。这同时解释了"观察面 ⊋ 可修改面"。

### 1.1 硬不变量：输入侧收窄，输出侧不干预

**这一条约束所有层、所有方法接入，违反即设计错误。**

框架可以决定一个方法**看到什么**（feedback view / F 阶梯 / 输入 allowlist /
组件适用范围），但**不得决定它"要不要做、能做什么"**。方法的输出算子——更新、弃权、
换策略、改哪个 component——完全归方法自己。

**最容易被违反的形式：用 benchmark 声明的任务元数据给方法设闸门。**
`expected_persistence_signal` / `mechanism` / `category` / `bucket` 描述的是**任务被设计
成考察什么**，不是**方法的能力边界**。用它决定"这个 family 允不允许更新"是把
benchmark 的设计意图当成了方法的能力，属于输出侧干预。

`not_applicable` 只有在**由方法自身能力注册表推出**时才合法（"我没有这条通道"）；
由声明元数据推出的一律禁止。我们在 §3.7 量化了这条错误的代价。

**推论：声明元数据也不得中止一次运行。** 一个缺失或部分声明的 family 只能被**记录**为
"声明不完整"，不能因此 fail——否则元数据又变成了一道闸门。（实现时踩到过这一点：
把一个纯标签函数写成会 `raise`，立刻让非 native 路线的合法 run 失败。）

---

## 2. 层 1 修订

### 2.1 统一三套词汇表（必须先做）

现状 `[V]`：

| | 1 | 2 | 3 | 4 | 5 | 6 |
| --- | --- | --- | --- | --- | --- | --- |
| `MemoryComponent` | extraction | persistence | organization | retrieval | exposure | use |
| `PolicyLayer` | **trigger** | **source_selection** | extraction | **admission** | **commit** | exposure |
| `MemoryHookPoint` | **formation** | persistence | retrieval | exposure | use | **outcome** |

**统一方案**：

- **Component 保持六个不变**（文献验证过，且是论文面向读者的分类）；
- **`PolicyLayer` 从 component 派生**，不再独立枚举：
  - `trigger` → 移出，成为 Binding 维度（§1）；
  - `source_selection` → 并入 `retrieval`（"从哪个源检索"是 retrieval 的一部分）；
  - `admission`（决定写不写）+ `commit`（真正落盘）→ 合并为 **`persistence`
    的子阶段**（`persistence.admit` / `persistence.commit`）；
  - `extraction` / `exposure` → 保持同名；
  - 缺失的 `organization` / `use` → 补上对应的 policy 槽。
- **`MemoryHookPoint` 从 component 派生**：hook point = **事件 × component**，不再
  与 component 同名混用。`formation` 统一改称 `extraction`；`outcome` 移入层 2
  （它是跨轮反馈的入口，不是 task 内 component，见 §2.4）。

### 2.2 六组件的定义（不变）

| Component | 定义 | 当前实现状态 |
| --- | --- | --- |
| extraction | 什么信息形成候选记忆 | 可执行 contract + 静态 policy `[V]` |
| persistence | add / merge / overwrite / expire / delete（含 admit / commit） | 可执行 contract + 静态 policy `[V]` |
| organization | 去重、摘要、索引、压缩、evict | **薄层** `[V]` |
| retrieval | 何时检索、从哪个源、如何排序 | **薄层** `[V]` |
| exposure | 检索结果是否/何时/以何形式进入 context | **薄层** `[V]` |
| use | agent 如何验证、采用或拒绝记忆；结果归因 | **薄层** `[V]` |

### 2.3 修订 E1：拆分"写回"的两种情形

**v1 不变量**（过严）`[V]`：

> retrieval / exposure **不得反向改写 memory**

**问题**：EvolveMem 的 **entity reinforcement** 会把"成功检索过的实体"的可检索性
提升——即把下游结果**反向写进已有条目的元数据** `[A]`。这是合法机制，被 v1 一刀切禁止。

**v2 修订**：

| 情形 | 判定 |
| --- | --- |
| 任务**内**、由 retrieval/exposure 隐式写回 | **禁止**（保持 fail-closed） |
| 任务**后**、由显式 policy 触发、带 receipt 与 provenance 的元数据更新 | **允许** |

即新增一条**显式反馈边 `use → persistence`**（携带 `use` 阶段的归因结果作为输入），
且这条边必须走 persistence 的 policy + receipt，不能绕过。

⚠️ 注意：这条边也是 §4（缺口 B）的消费方。

### 2.4 修订 E2：`exposure` 对可执行记忆的显式分支

v1 假设"记忆是进入 context 的文本"。但 MemEvolve 会把经验蒸馏成**可复用工具**、
SkillWeaver/Agent-KB 存 **API library** `[A]`——此时
`retrieval → exposure → use` **collapse 成一次直接调用**，**没有注入发生**。

**v2 修订**：`exposure` 必须有两个显式分支：

```text
exposure.injected   # 文本进入 context（现有证据：位置 / 预算 / render identity）
exposure.invoked    # 可执行单元被 harness 直接调用（证据：调用 id / 参数 digest / 结果）
```

`invoked` 分支不得伪装成 `injected`（否则 "injection 证据" 会失真）。

### 2.5 ⭐ `exposure` 升级为**候选方法槽**

调研结论 `[A]`：**`exposure` 是全领域最薄的阶段**——7 个方法里只有 EvolveMem 和
MemPro 把"记忆如何进入 context"当作一等可优化对象；其余全部硬编码"top-k 拼进
prompt"，从不质疑格式、位置、注入时压缩、甚至**是否注入**。

而 RSIMem **已经有**：`exposure` component、injection evidence（candidate / decision /
position / token budget / render identity）、`DeterministicExposurePolicy`、
`InjectionReceipt` `[V]`。

**结论：`exposure` 不应再停留在"薄层适配"，而应作为第一个非 extraction 的
方法槽来建设。** 这是少数几个"领域空白 + 我们已有基础设施"重合的位置。

⚠️ 一条可引用的负面结果：Recuris 的 `StandingInject` docstring 自述
"**Weak-model evidence says this is nearly ineffective for behavioural skills**"
`[V]`——无条件注入对行为类技能几乎无效。建议在暴露策略设计时复核这一条。

---

## 3. 层 2 新增：campaign lifecycle

参考实现：Recuris 的 driver + `plan_schema.py`（**可执行**，非概念）`[V]`。

### 3.1 失败归属分类

Recuris 的形式化 `[V]`（`plan_schema.py:25-32`）：

```python
PATCHABLE_COMPONENTS = {"E", "W", "RHO", "C"}
NON_PATCH_OWNERS     = {"MODEL", "HARNESS", "BENCHMARK"}
COMPONENTS           = PATCHABLE | NON_PATCH | {"CEILING"}
OPPORTUNITY_STATES   = {"present", "absent", "unknown"}
PATCHABILITY_STATES  = {"memory", "external", "unknown"}
```

**这条直接推广了我们的 `not_applicable`**：我们现在按 family 的 surface 判
（EP/PC/PG → `semantic_extraction_surface_unavailable`）`[V]`；他们按**失败归属**判。

**v2 设计**：失败归属枚举

```text
owner ∈ {extraction, persistence, organization, retrieval, exposure, use,   # 可 patch
         MODEL, HARNESS, BENCHMARK,                                          # 不可 patch
         UNKNOWN}
```

不可 patch 的归属必须产出**显式的 not-applicable 记录**，而不是静默跳过。

### 3.2 每组件封闭动作空间

Recuris 的做法 `[V]`（`plan_schema.py:84-89`）：

```python
ACTIONS_BY_COMPONENT = {
    "E":   {"add_card", "edit_card", "remove_card"},
    "RHO": {"set_delivery", "edit_delivery", "remove_delivery"},
    "W":   {"set_wm", "set_board", "set_grounding"},
    "C":   {"set_checker", "remove_checker", "set_gate", "set_feasibility"},
}
```

**这是"降低搜索空间"的最硬形式：输出空间本身被枚举。** v1 只做输入侧收窄；v2 在
层 2 增加**动作空间的封闭声明**——注意这不违反"不约束方法的输出算子"原则，因为
**动作空间由每个方法自己声明**，框架只要求"声明必须是封闭集且可校验"。

**v2 设计**：每个方法必须提供 `ACTIONS_BY_COMPONENT` 式的映射；未声明的动作一律
拒绝（fail-closed）。

### 3.3 跨组件依赖校验

Recuris 的 `KERNEL_COUPLINGS` `[V]`：选 `receipt_binding_match` 就**必须**同时提供
`wm.schema.binding_key`，否则 patch 进入"不可取胜状态"（加了字段违反 plan 一致性，
不加违反 lint）。

**v2 设计**：把 v1 §2.3 的"跨 component dependency direction"做成**可加载时校验的
表**，而不是文档约定。至少要表达：

- `extraction` 只产 candidate；`persistence` 才产 mutation；
- `retrieval` / `exposure` 不得在任务内写回（§2.3）；
- 任何 component policy 的声明能力必须与 `ComponentCapabilityRegistry` 一致。

### 3.4 更新过程记忆（update-process memory）

**这是 v1 完全缺失的**：`grep lesson|changelog|regression_suspect|prior_attempt`
在本仓库**零命中** `[V]`。

两个独立方法证实它是必需的：

- **Recuris** `[V]`：driver 每轮把 **review / lessons / ledger tail / changelog /
  regression suspects** 写成文件并重新注入；`validate_plan(..., blocked_keys, ...)`
  用 **`blocked_keys`** 封禁已试过并失败的 patch；`ledger_key(component, action, target)`
  给出结构化键。注释明确这是"让一轮可从 artifact 复现"的基础。
- **Janus** `[A]`：`Memory Momentum Trigger` 吃的是**过去候选更新的序列与偏差**，
  用来决定"要不要花评估预算"。

**v2 设计**：新增一等 artifact `CampaignLedger`，至少含：

| 字段 | 用途 |
| --- | --- |
| `attempt_key = (component, action, target)` | 结构化键，可封禁 |
| `blocked_keys` | 已尝试且被拒的 patch，不得重新提议 |
| `lessons` / `regression_suspects` | 跨轮自然语言经验（**注意 content-safe 边界**） |
| `ledger_tail` | 上一轮的门控算术与结果 |
| `code_revision` / `policy_lineage` | 与现有 `PolicyLineage` 对接 |

⚠️ **边界问题**：`lessons` 是自然语言，可能携带任务内容。必须声明它属于哪个
evidence plane，并做与现有 `_FORBIDDEN_KEYS` 一致的扫描。

### 3.5 观察面 ⊋ 可修改面

`[V]` Recuris 的 8 个事件都能观测，但只有 4 个可绑定策略。**v2 必须显式声明每个
方法/组件的"可观测集"与"可修改集"，且后者 ⊆ 前者。**

---

### 3.6 层 2 的方法提案（本框架的第一个方法）

**一句话**：把每次"尝试改进记忆系统"记成一个**带失败签名的结构化情节**，并用它来
**校准下一次更新的验收门槛**——既不硬性拦截，也不把全部历史日志重贴回去。

> 这是本框架第一个**方法级**提案（区别于 §2 的层 1 基础设施）。Recuris 只把日志
> **原样重贴** `[V]`；Janus 把它**压成一个标量** `[A]`；两者都**没有按签名校准门槛**
> （Recuris 用固定 bootstrap + `reg_cap` `[V]`，Janus 用固定阈值 `[A]`）。

三个机制，按可验证性排序：

| 机制 | 做什么 | 需要层 1？ | 状态 |
| --- | --- | --- | --- |
| **M1 无余量弃权** | 基线在该评测集已满分 → 更新不可能改善 → 弃权 | **不需要** | **已在冻结数据上验证有效**（§3.7） |
| ~~M2 按签名校准门槛~~ | ⛔ **已撤销，见 §3.6.2**：回放实测误杀 13 个有益、几乎等于全拒 | 需要 | **被自己的数据证伪** |
| **M3 检索式收窄** | 只把同签名最相关的 k 条历史情节喂给 updater，而非全部日志 | 需要 | 待情节积累 |

~~**M2 是核心差异点**~~ → **改为：量化"在报告集上选"的代价（§3.6.3）才是核心差异点。**
M1 是唯一既安全又可部署的正收益规则。

**结构性观察**：M1 **不依赖层 1**（只需基线分数），M2/M3 依赖层 1 的证据。
**第二层能独立产生价值，第一层让它更强** —— 这是两层都必要的论据。

#### 3.6.1 ⚠️ M2 的两处修正（由冻结数据实测得出，2026-09-15）

原表述"M2 = 用同签名历史情节的**结果方差**决定门槛"有**两个问题**，都必须修：

**修正一：按签名的原始方差在 n=58 的规模下估计不出来。**

58 次真实更新是 M2 能用的**全部**样本。按不同签名定义分组的实测：

| 签名定义 | 组数 | 最大组 | 中位 | ≥10 样本的组 |
| --- | ---: | ---: | ---: | ---: |
| 声明面（`memory`/`skill`/…） | 5 | 24 | 9.0 | 2 |
| 声明面 × B0 桶 | 11 | 9 | 6.0 | **0** |
| family | 26 | 3 | 3.0 | **0** |

→ **签名粒度本身就是架构约束**：太细则每组 3–9 个样本，非参数方差估计无意义。

**修正二（更重要）：方差单独不能作为门槛，否则会砍掉最有益的组。**

| 签名 | n | mean Δ | sd |
| --- | ---: | ---: | ---: |
| `skill` | 24 | **+0.0463** | **0.1180** |
| `memory` | 19 | +0.0020 | 0.0306 |
| `session_search` | 9 | +0.0062 | 0.0561 |

`skill` 的方差最大（sd 3.9× 于 `memory`），但**它的均值也最大**。
"高方差 → 提高门槛"会把**唯一一个真正在赚钱的组**挡掉——**这正是 §3.7 结论 2
那个 −0.0171 的同一个错误，换了个变量重犯。**

#### 3.6.2 ⛔ **修正三（决定性）：M2 被我们自己的回放工具证伪，已撤销**

我把"M2 = 门槛设在下置信界"写成提案后，**把它实现出来并在冻结数据上回放了**
（`src/rsimem/campaign/acceptance.py` + `experiments/analysis/acceptance_replay.py`，
含测试）。结果**推翻了 M2**：

| 规则 | 可部署？ | 接受 | 误杀有益 | 拦对有害 | 反事实均值 Δ |
| --- | --- | ---: | ---: | ---: | ---: |
| `no_gate`（AdaMem / MemQ 现状） | ✅ | 58 | 0 | 0 | +0.0219 |
| `fixed_threshold(0.003)`（**EvolveMem 现状**） | ❌ **在报告集上选** | 17 | 0 | 9 | +0.0293 |
| `M1` 无余量弃权 | ✅ | 50 | **0** | 1 | **+0.0231** |
| **`M2` 校准 LCB**（本节提案） | ✅ | **3** | **13** | 9 | **+0.0011** |

**M2 只接受 3 个更新、误杀 13 个有益的**，几乎等于"全部拒绝"。
而且我上一版算错了一个符号：`skill` 的 LCB 是
`0.0463 − 1.96×0.1180/√24 = −0.0009`（**负**，我此前误写 +0.0011）。

**根因不是公式错，而是样本量根本不够**：24 个样本、sd 0.118，统计上**无法**断定
该签名的期望收益为正。所以 M2 拒绝 `skill` 是**正确行为**——**结论是这套数据规模下
"从历史校准门槛"不可行**。

#### 3.6.3 ⭐ 回放真正的发现：**量化了"在报告集上选"值多少钱**

把上表按**可部署性**重新看，才是这一轮真正的结果：

```text
可部署（决策时看不到候选自己的结果）：
  M1 无余量                +0.0231   （相对无门 +0.0012）
  M2 校准 LCB              +0.0011   （相对无门 −0.0208，有害）
不可部署（必须在报告集上测一次候选才能决策）：
  fixed_threshold(0.003)   +0.0293   （相对无门 +0.0074）
```

**"在报告集上选"这一项（+0.0074）比唯一可部署的真实改进（M1，+0.0012）大 6 倍。**

⇒ **这直接给出了对领域固定门的方法学批评，而且是我们自己数据算出来的**：
EvolveMem 的 `δ=0.003` 门之所以看起来有效，主要来自**它在报告集上选择**，
而不是决策本身更聪明。这条比"我们的校准门更好"**更强也更诚实**。

**因此卖点 B 的构造性一半改为 M1（+ 量化 peeking），M2 撤销。**
M1 的价值不在于幅度，而在于它是**结构性论证**（基线满分时改动不可能改善），
不依赖任何统计估计，所以**在样本量不足时仍然安全**。

### 3.7 首个实证：冻结数据上的起飞前过滤验证

**数据**：`outputs/adamem_mem0_full_trajectory_26family_20260912/`
（26 family × 3 replicate，B0/B2，revision `2dec367`）。78 个 B2 run，58 个真正执行了
更新。**离线回放，未消耗任何 provider 配额。**

**基线分布**（"变化"的判定阈值 `|delta| > 0.01`；阈值取 0 时为 11 有害 / 17 有益 /
30 无变化，取 0.02 时为 8 / 15 / 35 —— 结论对阈值不敏感，但**引用数字必须写明阈值**）：

| 效果 | 次数 |
| --- | ---: |
| 有害（delta < −0.01） | **9** |
| 有益（delta > +0.01） | **16** |
| 无变化（\|delta\| ≤ 0.01） | 33 |

**规则对比**（"反事实"= 被拒的更新视为弃权、delta 记 0；聚合口径与正式一致，
replicate 级 macro）：

| 规则 | 拦下 | 拦对有害 | **误杀有益** | 反事实均值 | 相对基线 |
| --- | ---: | ---: | ---: | ---: | ---: |
| （不过滤） | 0 | — | — | +0.0215 | — |
| **M1 无余量（B0 ≥ 1.0）** | 14 | 2 | **0** | **+0.0231** | **+0.0016** |
| M1′ 门槛 B0 ≥ 0.95 | 14 | 2 | 0 | +0.0231 | +0.0016 |
| M1″ 门槛 B0 ≥ 0.85 | 19 | 2 | 1 | +0.0224 | +0.0009 |
| M1‴ 门槛 B0 ≥ 0.80 | 22 | 2 | 2 | +0.0210 | −0.0005 |
| 按 family 声明面不匹配 | 39 | 7 | **14** | +0.0045 | **−0.0170** |
| `prefix` 无 mutation | 19 | 5 | 5 | +0.0188 | −0.0027 |
| `updater` 输出 token < 100 | 0 | 0 | 0 | +0.0215 | 0（无信号） |

**三条结论**：

1. **M1 成立，且是数学上必然的**：基线满分时更新不可能改善，因此**零误杀**。
   门槛 0.95 与 1.00 结果一致，更低门槛开始误杀 → **不像过拟合，而是无余量逻辑**。
   代价是覆盖面小（14/58）。

2. **"按 family 声明面不匹配"这条直觉规则被证伪**：拦对 7 个有害，却**误杀 14 个有益**，
   总体 **−0.0170**。原因：`expected_persistence_signal` 只声明该任务**被设计成考察
   哪种机制**，而运行时 agent 的**所有记忆通道都开着**——所以"打在声明面之外"的补丁
   **确有真实影响**。
   ⚠️ **直接含义**：HermesNative 路线当前把 19/26 family 判为 `not_applicable`，
   **很可能在丢弃真实收益**；L3 尚未运行（provider 阻塞），**现在是复核该闸门的时机**。

   **2′. 更本质的解释（本节的第二个重要发现）：闸门真正选中的不是"机制匹配"，
   而是"没有余量"。** 把 26 个 family 按**声明的持久化信号**分组，效果差异是压倒性的：

   | 分组 | family 数 | 基线 B0 均值 | 更新净收益 ΣΔ | 均值 Δ |
   | --- | ---: | ---: | ---: | ---: |
   | `memory`（闸门**放行**） | 7 | **0.849** | **+0.0129** | +0.0018 |
   | `skill` / `session_search` / `mixed`（闸门**跳过**） | 19 | **0.583** | **+0.4803** | +0.0253 |

   即：**闸门恰好保留了唯一一组"改了也没用"的 family，并把唯一一组"确实有用"的
   family 全部丢掉。** 逐 family 看，Δ 与基线的单调关系远比与声明信号的关系干净：

   | 基线 B0 区间 | 典型 family | Δ |
   | --- | --- | ---: |
   | 0.29–0.47（余量大） | PC03, PC02_02, PC01_02 | +0.065 / +0.125 / **+0.264** |
   | 0.6–0.8（余量中） | PG02, PG04, PG06, SM07 | +0.011 / +0.014 / +0.024 / +0.036 |
   | **= 1.000（无余量）** | SM03, SM04, SM06 | **0.000 / −0.023 / 0.000** |

   三个基线已经满分的 family **全部**落在 `memory` 组内，且其中两个恰好 +0.0000、
   一个 **−0.0227**（唯一的组内有害）。这与**结论 1（M1 无余量弃权）完全一致**，说明：
   **预测 AdaMem 是否有效的变量是"基线余量"，不是"声明的机制面"。** 在这套 benchmark 上
   两者是**系统性反相关**的——`semantic-targeted` 块被有意设计成 baseline 的强项
   （B0 = 0.85），而 `cross-workflow` 是长跨工作流任务，baseline 只有 0.58。
   因此 `not_applicable` 闸门**选择了一个与收益反相关的变量**，其 −0.0170 不是偶然。
   **层 2 的正确替代不是"改判 applicable"，而是改用余量/校准量做准入。**

3. ⭐ **失败签名预测的是"方差"，不只是"方向"** —— 本节最重要的发现：

   | 分组 | n | 有害率 |
   | --- | ---: | ---: |
   | `prefix` 无 mutation | 19 | **26.3%** |
   | `prefix` 有 mutation | 39 | 10.3% |
   | 总体 | 58 | 15.5% |

   即"机制未触发"这组的危险率是基线的 **2.5 倍** —— **有真实的分类能力**。但拦掉整组
   仍然亏：

   | 该组内 | n | 平均 delta | 合计 |
   | --- | ---: | ---: | ---: |
   | 有害 | 5 | −0.0470 | −0.2351 |
   | 有益 | 5 | **+0.0896** | **+0.4480** |

   **有益更新的幅度接近有害的两倍** → 拦整组省 0.2351、损失 0.4480，净亏。

   **解释**：`prefix` 没有任何写入时，改动抽取策略是**高方差干预**——可能很糟，也可能
   很好。**因此正确用法不是"拦截"，而是"提高验收门槛"**（即 M2）。这也**解释了为什么
   Recuris / Janus 必须持有 held-out 验证门**：签名显示高方差时，必须先验证再提交。

**方法学边界（防止过度解读）**：

- 样本量小：58 次更新、**仅 9 次有害**；测了 7 个特征 → **存在多重比较风险**。
  结论 3 有机制故事支撑（且与"无 mutation"分组同源），可信度较高；其余不应视作定论。
- **冻结数据没有验收门**（AdaMem 协议是"提了就改"）→ **M2 无法在这批数据上检验**，
  必须做前瞻实验。
- 因此：**冻结数据能提供的信息已基本榨干**。

---

## 4. 缺口 B：memory-creation provenance 边

**MemQ 的核心机制** `[A]`：节点=记忆 ID，边=子→父，父="创建这条记忆时任务检索到的
记忆 ID"。凭此把终局奖励沿图反向传播（权重按 `(γλ)^depth` 衰减），实现**跨多步的
credit assignment**。

**来源**：harness 插桩（runner 的 `memid_pair`，FIFO 上限 10000），**轨迹里推不出来**。

### 我们这边的现状（已核实）`[V]`

- **两端都有**：
  - stage 4 的检索证据在 ledger 里（`RETRIEVED` 事件带 `candidate_artifact_ids` /
    `selected_artifact_ids`）；
  - stage 2 的 mutation 在 operation graph / receipts 里（新 `artifact_id`）。
- **join 没有**：
  - `OperationTrace.related_artifact_ids`（`mem0_flat/policy.py:402`）存在，但只被当
    **过滤器**用（`semantic_loop.py:163` 判断 UPDATE 目标是否合法），**未整体持久化进图**；
  - `MutationEdge`（`operation_graph.py:310`）对 **ADD 不带 `target_artifact_id`**，
    所以"这条新记忆创建时哪些记忆可见"**无法从图里重建**。

### v2 设计

新增一等契约 `MemoryCreationProvenance`（层 1 产出、层 2 消费）：

| 字段 | 说明 |
| --- | --- |
| `created_artifact_id` | 新记忆 |
| `visible_artifact_ids` | 创建时被检索/注入的集合 |
| `observed_at_event` | 绑定的触发事件 |
| `run_id` / `episode_id` / `task_id` | 与现有 identity 对齐 |
| `evidence_plane` | 必须声明（见 §5 与 §3.4 的边界问题） |
| `edge_digest` | 自校验身份（沿用现有 digest 惯例） |

**产出点**：`semantic_loop` / `live_writeback` 在 ADD 时，从 stage 4 的检索证据取
`visible_artifact_ids`。
**消费点**：层 2 的 credit assignment（若接入 MemQ 类方法）与 §2.3 的 `use → persistence` 边。

⚠️ 由于 MemQ 的边是 **FIFO 淘汰**的，v2 明确要求我们的实现**持久化**（不淘汰），
并在 audit 中校验边的完整性。

---

## 5. 缺口 C：资源遥测通道

来源 `[A]`：MemEvolve 的适应度是显式三目标 Pareto `(Performance, −Cost, −Delay)`；
MemPro 记 per-version cost；EvolveMem 跟踪 token budget。

**这些既不在轨迹里，也不是 grader 输出**——需要 token 计数器、计时器、计费插桩。
而 v1 六组件没有任何一个表达"因为太贵而改记忆"。

**v2 设计**：在 evidence plane 中新增 **`resource_telemetry`** 通道，包含：

```text
input_tokens / output_tokens / cache_* / reasoning_tokens / request_count
wall_time_ms / step_count / retry_count / tool_call_count
```

⚠️ 与现有 `usage_accounting` 契约的关系：**已有一半**——RSIMem 已经记录请求级
`model_call_usage` 与 episode 级 `model_usage` `[V]`。v2 要做的是：
**把它从"账本"升格为"可供 updater 消费的反馈通道"**，并明确它是**独立于正确性的
第二个优化目标**。

⚠️ 注意它属于 `benchmark_audit` 还是 `pure_process` 平面，需要在实现前定清
（现有 `evidence_planes.py` 只允许 3×2 的 plane×source 组合）`[V]`。

---

## 6. F 阶梯修订：区分两种用法

调研发现的强信号 `[A]`：**MemQ 试过把过程事件当奖励——结果是显式 no-op**
（`record_retrieval_traces` / `decay_traces` 在 structural 模式下是空函数）。他们最终
把检索事件当作**结构**（DAG 的边），而不是奖励。

**v2 修订**：F 阶梯的每一档必须声明**用途**，而不是只有内容：

```text
F0 = {}
F1 = {terminal_outcome}
F2 = {terminal_outcome, trajectory}
F3 = {terminal_outcome, trajectory, canonical_events}
F4 = {..., provenance_joins}
F5 = {..., counterfactual_replay}
```

| 用途 | 含义 |
| --- | --- |
| `as_reward` | 拿该通道**打分**，驱动更新 |
| `as_structure` | 拿该通道**建图/建索引**，供后续归因 |

**可检验的假设**（没有任何现有方法做过这个对比）：

> `canonical_events` 作为 `as_reward` 可能无效，作为 `as_structure` 才有效。

这也解释了为什么 MemQ 的 Q 学习**只用终局 outcome 作奖励**，却需要 DAG 作结构。

⚠️ 与 §3.4 的调用：`provenance_joins`（F4）正是 §4 那条边的输入。

---

## 7. 与本仓库现有代码的映射

| 设计项 | 涉及文件 | 动作 |
| --- | --- | --- |
| §2.1 统一词汇表 | `memory/component_policy.py`、`memory/policy_contracts.py`、`memory/hook_contract.py` | **重构**（三套合一） |
| §2.3 E1 反馈边 | `memory/policy_contracts.py`（SafetyBoundary）、`memory/semantic_loop.py` | 修订不变量 + 新增显式边 |
| §2.4 E2 invoked 分支 | `memory/contracts.py`（`MemoryEventKind`）、`memory/runtime.py` | 新增事件类型 |
| §2.5 exposure 方法槽 | `memory/component_policy.py`（`ComponentPolicy.__post_init__` 目前对非 extraction/persistence 直接 raise）`[V]` | **放开四个组件**并定义动作空间 |
| §3 层 2 | 新增模块（建议 `src/rsimem/campaign/`） | 新建 |
| §4 provenance 边 | `memory/semantic_loop.py`、`memory/operation_graph.py`、`memory/live_writeback.py` | 新增契约 + 产出点 |
| §5 资源遥测 | `memory/evidence_planes.py`、`evaluation/usage_accounting` 相关 | 升格为反馈通道 |
| §6 F 阶梯 | `benchmarks/past/adapter_contracts.py`（`_FEEDBACK_ALLOWLIST`） | 增加"用途"维度 |

**注意**：其中 §2.5 会碰 `component_policy.py`，而它是主线 Agent 的区域。
按协作约定，动它之前必须在 `docs/agent_coordination.md` 登记。

---

## 8. 交接给执行 Agent 的工作包（按依赖排序）

| # | 工作包 | 依赖 | 需要 provider |
| --- | --- | --- | --- |
| W1 | §7 的 C 类缺陷修复（C1–C7） | 无 | 否 |
| W2 | §3.4 `CampaignLedger` 契约 + 测试 | 无 | 否 |
| W3 | §4 `MemoryCreationProvenance` 契约 + 产出点 + 测试 | W2 的 identity 约定 | 否 |
| W4 | §2.1 词汇表统一（重构） | 必须先出迁移方案与测试基线 | 否 |
| W5 | §2.5 四个组件的动作空间声明 + `ComponentPolicy` 放开 | W4 | 否 |
| W6 | §2.3 / §2.4 不变量修订 | W5 | 否 |
| W7 | §5 资源遥测升格 | 需先定 plane | 否 |
| W8 | §6 F 阶梯"用途"维度 | 无 | 否 |
| W9 | L3 provider 正式 run | provider 恢复 | **是** |

**每个工作包的验收**：全量 pytest（当前基线 `881 passed`）、`compileall`、
`git diff --check`、以及**不得改变主实验输入 `request_digest`**（P4 的硬性前置）。

---

## 9. 未决事项与证据等级

**必须在实现前定清的**：

1. §5 资源遥测属于哪个 evidence plane？
2. §3.4 `lessons` 的自然语言内容如何做 content-safe 边界（可能携带任务内容）？
3. §2.1 词汇表统一是"重命名"还是"保留旧名做别名"？（影响已冻结 artifact 的可读性）
4. MemCoE 的 memory policy 会被训练（GRPO，权重更新）`[A]`——
   `MethodCapabilities` 是否需要一个 `trains_memory_policy: bool` 声明？
   （否则 "training-free" 的资源口径不成立。）

**§3.7 的实证新增的待决事项**：

5. **HermesNative 的 `not_applicable` 闸门需要复核**：§3.7 结论 2 显示"按声明面拒绝"
   在 Mem0 路线上**净亏 −0.0170**。L3 尚未运行（provider 阻塞），
   **应在启动前决定**：保留该闸门、放宽、还是改为"改而不拒但记录 not_applicable"。
   这是当前**最高优先级的协议问题**。
6. **M2 需要前瞻实验**：校准门槛 vs 固定门槛。冻结数据无验收门，无法离线验证。
   需要的最小实验设计：同一批 family × replicate，一半用固定门槛、一半用按签名校准的
   门槛，比较"拦对有害 / 误杀有益"的比率与净效果。
7. **M1 是否进实现**：M1（无余量弃权）已验证零误杀但覆盖面小（14/58）。
   需决定它是否值得作为协议的一部分（它同时也是"饱和 family 报告"的一部分——
   主表里若干 family 的 B0 已接近满分，这本身就是论文应该说明的现象）。

**证据薄弱、不可单独作为设计依据的**：

- 所有 `[A]` / `[S]` 标注的结论：调研子代理**取不到 arXiv 全文**（沙箱 DNS 限制），
  方法内部细节来自官方 README 与代码，但**论文自己的消融表未被读取**；
- Recuris 的论文正文未读（我们只有源码 + README + docs/）；
- MemEvolve / ALMA / EvolveMem / MemPro / MemCoE 的跑分与 venue 多数**未核实**；
- §3.7 的实证样本量小（58 次更新、9 次有害），**存在多重比较风险**，只有结论 1、3
  有理论/机制支撑，结论 2 的"净亏"幅度应谨慎表述。

**建议**：在写论文的方法描述前，对要接入的每个方法**实际跑通其官方仓库**，
而不是依赖摘要。
