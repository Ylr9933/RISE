> 历史文档，保留整理前的研究记录。文中的状态、代码路径和结果应按当时版本理解。
> 完整上下文与原始相对链接见 [整理前的版本](https://github.com/Ylr9933/RISE/blob/71310c4e68c65a21904f631b1fc31909967d03ac/docs/round_loop_protocol.md)。

# 多轮更新协议（Round Loop）—— 我们自己的扩展

Status: **`我们的协议扩展`** —— 用户 2026-09-16 拍板。
Date: `2026-09-16`

> ⚠️ **这不是 PAST-Bench 的原生设计。** 基准的 agent **从不修改自己**——
> README 原文全是 "improve by learning from its past experience" /
> "retain experience" / "cross-session improvement"，且
> `grep self-modif|rewrite.*agent|evolve.*architecture` 在 `benchmarks/past-bench/src/` **零命中**。
> 基准的 `teach_rounds`（只在 `single_task` 模式）也是"重复同一任务 + 反思写记忆"，
> **改的是记忆内容，不是记忆系统的规格**。
>
> **论文里必须声明本协议是我们加的。**

---

## 1. 为什么需要它：两种"迭代"

| | 什么在变 | "recursive" 指什么 | 谁在做 | 基准支持吗 |
| --- | --- | --- | --- | --- |
| **(a) 经验累积** | 记忆的**内容** | 任务序列递归（后面复用前面） | PAST-Bench、Hermes+ | ✅ `teach_rounds` |
| **(b) 规格自修改** | 记忆系统的**规格**（配置/代码/提示词） | 方法的输出成为它下一轮的输入 | Recuris、MemEvolve、EvolveMem、MemPro、**AdaMem** | ❌ **没有** |
| **(c) 元递归** | 改进算子本身 | 改进的**速度**被改进 | 基本没人做 | ❌ |

**领域的词混着这三件事。基准测 (a)，方法做 (b)，本协议补的是 (b)。**

---

## 2. 协议

```text
for k in 1..N:
    ┌─ prefix ─┐  在 policy_{k-1} 下跑        ← 训练集
    └──────────┘
    ┌─ suffix ─┐  在 policy_k 下跑            ← 报告集（每轮都跑，得到 s_k）
    └──────────┘
    feedback = prefix 的 F2 视图（trajectory + terminal_outcome）
    policy_k = update(parent = policy_{k-1}, feedback)
```

**顺序是"先更新、后评测"**，所以 `s_k` = **做了 k 次更新之后**的分数。
`s_0`（无更新）就是已有的 B0。

### 2.1 关键不变式（必须守住）

1. **更新器只读 prefix**（现有约束，`admem_launcher.py:389`
   `build_pure_process_feedback(trace_paths=_trace_paths(prefix_root))`）。
   ⇒ **评测集永远不喂给任何一轮**，所以 eval cohort 在所有轮次上都 held out，**无泄漏**。
2. **prefix 每轮重跑**（在新 policy 下）⇒ trace 变化 ⇒ **每轮证据不同**。
   这是它成为真反馈环（policy → 行为 → 证据 → policy）而不是"重复施加同一信号"的原因。
3. **policy 累积**：`policy_k` 的 parent 是 `policy_{k-1}`（不是 root）。
   `AdaMemPolicyReceipt` 已有 `parent_policy_version` / `candidate_policy_version`。

---

## 3. 反馈视图：**从 F2−outcome 提到真正的 F2**

用户 2026-09-16 拍板：**给 outcome**。

**依据（`[V]`，Recuris 源码）**：Recuris 的诊断器输入 `Results`
（`Recuris/src/recuris/metaagent/downstream.py:186`）含

```python
matrix: dict            # task_id -> [0/1]×seeds     ← outcome
trajectories: dict      # task_id -> transcript      ← 轨迹
failing: list           # 哪些任务失败
failure_details: dict   # 从 grader 的 reward_info 提取
failure_owners: dict    # 失败归属
fingerprint: dict       # harness 插桩
```

⇒ **Recuris 同时给 outcome + 轨迹 + grader 细节 + 插桩指纹。**
而我们此前只给 prefix 轨迹、**连 outcome 都不给** —— 按 F 阶梯，
`F2 = {terminal_outcome, trajectory}`，**我们当时的视图不在阶梯上**（是 F2 减 outcome），
**比领域所有方法都严苛，也就无法与它们同边界比较**。

**实现**：已存在 `build_outcome_only_feedback`
（`experiments/adamem/adamem_runtime.py`），它从 prefix 的 `grading_result` 事件
提取 `{task_id, passed}` —— **与 Recuris 的 `matrix` 同为二值**，可直接对齐。

⚠️ **一个契约张力（已记录，未解）**：`admem_adapter._FORBIDDEN_KEYS` 含
`"task_score"` / `"score"`，所以**连续分数进不来**，只能给 `passed` 布尔。
这与 Recuris 的二值矩阵一致，但**与 EvolveMem 的连续分数不一致**。
若要给连续分数，需要显式的边界决定（该字段属于哪个 evidence plane）。
**当前决定：先给 `passed`**（F2 的 `terminal_outcome` 由此满足）。

---

## 4. 每轮评测（用户要求）

**每轮都跑 suffix** → 得到 `s_1, s_2, ..., s_N`，**一条 RSI 改善曲线**。

- `s_k` 只取 suffix 里的 `evaluation` episode（EP01 是 `i04_eval_near` + `i05_eval_far`）
- suffix 里的 `learn` / `control` **不计分**（control 用于抓"作弊"）
- 评测 episode 用 `history_mode: from_anchor` 从 `*_post_learn` 克隆状态
  ⇒ 理论上不污染主状态，**但需要验证 `persistence_allowed` 下 eval 的写入去向**

---

## 5. 成本

| 方案 | 形态 | 相对单遍 |
| --- | --- | --- |
| 主表（1 轮，配对 on/off） | prefix+suffix ×2 变体 | **2×** ≈ 9h |
| **迭代曲线（N 轮，每轮评测）** | N × (prefix+suffix) | **N×**（N=3 → 3×） |
| 合计（N=3） | | **≈ 5× ≈ 22h** |

**可断点续跑**（已有 accepted `batch_result.json` 的 batch 会跳过）。

**可省的地方**：迭代曲线那一臂**不需要配对**（配对是给基准 `AblationLift` 用的，
主表已经有）。所以只需 `with_persistence`。

---

## 6. 实现要点（3 处改动 + 循环）

| # | 位置 | 现状 | 改动 |
| --- | --- | --- | --- |
| 1 | `admem_launcher.py:271` | `policy_root = AdaMemPolicy.root()` **硬编码** | 加 `parent_policy` 参数 |
| 2 | `admem_launcher.py:409` | `update_policy(parent=policy_root, ...)` | 用参数 |
| 3 | `admem_launcher.py:423` | `policy_active.json` **已写但无人读** | 下一轮读它当 parent |
| 4 | 外层 | 单遍 | 套 `for round_idx in range(1, N+1)` |
| 5 | 反馈 | `TRAJECTORY_ONLY` | 加 outcome 字段（F2） |

### 6.1 每轮必须落盘的东西（**这就是 layer 2 的 `CampaignLedger`**）

用户指出：**这个循环让 layer 2 变得承重**——因为必须跨轮存储 policy 与其历史。

| 字段 | 用途 |
| --- | --- |
| `round_index` | 轮次 |
| `parent_policy_version` / `candidate_policy_version` | **policy lineage** |
| `request_digest` / `patch_digest` | 该轮更新的身份 |
| `feedback_view` | 该轮给的是什么档（F1/F2/F3） |
| `round_score` | **该轮的 `s_k`** |
| `outcome` / `reason_code` | updated / no_update / … |
| `cost` | 该轮 token / 时间（缺口 C） |

---

## 7. 定位影响（必须一起改）

**⚠️ Recuris 的 `gates.py` 已经实现了我们为 layer 2 设计的全部四个契约：**

| 我们设计的 layer 2 | Recuris `gates.py` |
| --- | --- |
| `AcceptanceRule`（验收决策） | **`held_out_paired_gate`**（唯一准入闸门，配对显著性 + `reg_cap`） |
| content-safe 边界（禁 gold answer） | **`leakage_check`** |
| `mechanism_fired` 校验（E2） | **`fingerprint_verify`** |
| **`CampaignLedger`（缺口 D）** | **`Ledger`**（do-not-repeat） |

其 docstring 自述：*"four gates, all of them code … decided by arithmetic over
**held-out outcomes** … That asymmetry is **the load-bearing part** of the whole system."*

**⇒ layer 2 的定位必须收窄**：不说"我们提出验收门 / ledger"，
改说"**我们把它做成方法无关、且与基准指标可对齐的版本**"
（`gates.py` 是 Recuris **内部**的：`Verdict` / `Ledger` / fingerprint 名字都是它私有的）。

**而本协议（多轮 (b) 迭代）是真正没有先例可对标的。**
Recuris 有 4 轮，但它的轮次是"跑 → 诊断 → 打补丁 → held-out 验证"，
**不是"评测集在每轮上重复测量以得到改善曲线"**。

---

## 8. 未决（跑之前必须定）

1. **每轮 eval 的写入去向**：`persistence_allowed` 下 eval 会不会污染主状态？**必须先验证**。
2. **suffix 的 `learn₂` 要不要进下一轮的反馈**？
   - 不进（当前设计）：更新器只看 prefix，轮次间证据变化只来自"prefix 重跑"
   - 进：证据逐轮增长，更像真 RSI，但要把 prefix 定义扩成"prefix + 已消费的 learn"
3. **连续分数**能否进反馈（见 §3 的契约张力）
4. **N = 几轮**？受限于每族只有 1–3 个 `learn` episode。若采用"固定 prefix"设计，
   N 不受 learn 数限制（因为 prefix 重跑）——**这是本设计相对"manifest 截断"的优势**

---

## 9. ⭐ 定义：什么才算 RSI（用户 2026-09-16 提出）

> **一次自我改进（self-improve）**：产物变好，**算子不变**。
> **递归自我改进（RSI）**：**算子因为看到自己的历史而变好**。
>
> （用户原话："不然我们这里不能叫做 RSI 了，只能说是重复多次的 self-improve。"）

**判据只有一条：更新器的输入里有没有它自己的更新历史。**

| | 产物（policy） | 算子（updater） | 该叫什么 |
| --- | --- | --- | --- |
| **无 ledger** | v1 → v2 → v3 累积 | **每轮失忆** | **重复的 self-improve** |
| **有 ledger** | v1 → v2 → v3 累积 | **看得到历次尝试** | **RSI** |

### 9.1 L 轴：层 2 的通道，**正交于 F 阶梯**

```text
F0 … F5   任务证据   —— 更新器知道多少「这一次任务跑成什么样」
────────────────────────────────────────────────────
L0        更新过程记忆：无                      ← 只是重复的 self-improve
L1        更新过程记忆：有历次 (改动, 结果, 决策)
L2        L1 + 未被采纳候选的反事实估计（可选，暂不做）
```

**定义：`RSI ⟺ L ≥ 1`。**

**为什么它是独立的一轴**：F 阶梯全是"任务内的证据"，而 L 是"**更新过程本身**的证据"。
前者描述 agent 做了什么，后者描述**我们改过它什么、结果如何**。两者互不蕴含。

**为什么它必须走 `InformationRequirement`**：L 是**层 2 的通道**，不在 F0–F5 内。
按 `docs/layer2_architecture.md` §3，方法必须**声明**它需要这条通道，
否则信息闭合审计会 fail-closed。**这是一条输入侧的增加，不违反不变量**（加通道 ≠ 限制输出）。

### 9.2 依据 `[V]`

- **Recuris 是 L1**：`gates.py` 的第 4 道门就是 `Ledger`，自述
  *"the `Ledger` -- the do-not-repeat record"*。所以它的诊断能看到历次尝试。
- **PAST-Bench 不是 L1，甚至不适用**：它的 agent **从不修改自己**
  （`grep self-modif|rewrite.*agent|evolve.*architecture` 在 `src/` 零命中）。
  **⇒ 它标题里的 "Recursive Self-Improvement" 按本定义并不是 RSI，只是 (a) 经验累积。**
- **我们当前的轮次循环（W6）如果不加 ledger，就是 L0** ⇒ 只是"重复的 self-improve"。

### 9.3 ⭐ 这给出一个**没人做过**的消融

**同一个轮次循环，跑 `L0` vs `L1`** —— 闭环到底有没有用？

- `L0`：每轮 update 只看到「当前 policy + 本轮 prefix」（现状）
- `L1`：每轮 update 另外看到「历次尝试的 (改动, 结果分, 决策)」

**这是本论文最独有的一格**：它直接检验"递归"是否有价值，
而不是像领域里那样把"重复自我改进"叫做 RSI。

### 9.4 硬依赖（顺序）

```text
W6（轮次循环，L0） ──必须先有──▶ B2.1（CampaignLedger） ──才能跑──▶ W6+L1 消融
```

**没有 ledger 的轮次循环不能叫 RSI。** 所以 `B2.1` 从"层 2 的一个契约"
升级为 **W6 的前置**。
