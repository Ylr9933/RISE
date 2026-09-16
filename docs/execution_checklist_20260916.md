# 执行清单（2026-09-16 起）

Status: **`current plan`** —— 取代 `implementation_handoff_checklist.md` 的 §6/§7 排期部分。
目标截止：**2026-10-12（10 月 ARR）**。今天 2026-09-16，剩余 **26 天**。

**承诺的方法（3 个）**：`AdaMem` / `MemQ` / `Recuris`。
**暂缓**：`MemEvolve`（形状不同：演化代码 + 每个候选跑一遍评测；留作 reach）。
**不做**：`MemPro`（更新器不在仓库）、`ALMA` / `MemCoE` / `Janus`（无任何标识符）。

**主表目标 8 行**（MemEvolve 暂缓后）：

| Layer | 行 |
| --- | --- |
| L0 | no memory（`AllMemoryOff`）✅ 已冻结 |
| L1 | native memory（`HermesNative`）✅ 已冻结 |
| L2 | AdaMem · MemQ · Recuris |
| L3 | 我们的方法 @ AdaMem · @ MemQ · @ Recuris |

---

## 文档地图（先看这里，避免找错文件）

| 文档 | 权威范围 |
| --- | --- |
| **`execution_checklist_20260916.md`（本文件）** | **当前计划。两条轨、做什么、做到什么程度、验收判据。** |
| `implementation_handoff_checklist.md` | 框架定义（§2）、**输入侧不变量 §3.1.1**、战略（§4）、已冻结内容（§5）、闸门复核（§7.1）。**排期部分已被本文件取代。** |
| `main_table_roster.md` | 主表 10 行结构、方法名册与可跑性、**每个方法要控制哪个 component**（§3.0.1）、接入顺序 |
| `layer2_architecture.md` | 层 2 的契约设计（`CampaignLedger` / `MemoryCreationProvenance` / `ResourceSample` / 信息闭合 / `AcceptanceRule`） |
| `lifecycle_design_v2.md` | 层 1 六组件修订（E1/E2、exposure 升级）、词汇表统一、§3.6 层 2 提案、§3.7 离线实证 |
| `l3_thesis_options.md` | **L3（我们的方法）候选空间**与判决实验。L3 内容**尚未定** |
| `paper_positioning.md` | 论文定位（**候选，未锁定**）、卖点证据、方法精读判决 |
| `mem0_retirement_plan.md` | mem0 退役计划与分层架构 |
| `current_experiment_results.md` | **论文主表** —— ⚠️ 2026-09-16 起旧四组表**作废**；`experiments/analysis/main_table.py` 已重写为读基准 `v2_ability_report.json`，输出 method × 四个 ability，旧分类**有意不保留** |
| `method_extractions/*.md` | 四篇方法的全文精读证据表（`[V]` 级，带定位） |
| `agent_coordination.md` | 跨 Agent 握手、决策登记、**只追加的 Log** |

## 0. 两条轨

| 轨 | 内容 | 需要 provider | 可并行 |
| --- | --- | --- | --- |
| **A** | **跑 AdaMem** —— 产出主表 L2 行 | ✅ 是 | 后台 ~5h |
| **B** | **架构完善** —— 补齐 layer 1 的 4 个 thin component + layer 2 | ❌ 否 | 全程离线 |

**A 与 B 并行**：A 是 5 小时的单次运行，B 是可测试的离线开发。

---

## 1. 全局约束（违反即返工）

1. **输入侧收窄，不干预输出决策**（`implementation_handoff_checklist.md` §3.1.1）。
   加通道 ≠ 限制输出，所以新增 component hook **不违规**；但不得让框架替方法做决定。
   新增 RSI 方法前先 grep 其 launch 路径是否存在"读 benchmark 元数据 → 决定是否更新"的分支，
   **有则必须先删再接入**。
2. **两代 artifact 不得混算**（§3.3）。目前已知两处：`trajectory_only` vs `full_trajectory`；
   `outputs/base_memory_formal_20260909/` 里的短/长 slug **两代聚合文件**（41 文件对 26 family）。
3. **不得改变主实验输入的 `request_digest`**（P4 硬性前置）。
4. **每个方法适配器必须暴露两个可替换槽位**：①更新算子（挂 component policy）
   ②**验收决策**（挂 `AcceptanceRule`）。**②必须在适配时就设计成可摘**，否则 L3 行做不出来。
5. **验收口径**：全量 pytest（当前基线 **`910 passed`**）、`compileall`、`git diff --check`。

---

## 2. 轨 A：跑 AdaMem

### A0 前置检查
- [ ] provider key 可用（已核实：`coding.tu-zi.com` + 3 个 `kuaipao.ai` 可用；`dmxapi.cn` 已失效）
- [ ] **确认工作树状态**：manifest 会记录 `code_revision`。若工作树为 `dirty`，可跑但
      不适合作为论文的冻结 revision；**建议先与主线确认没有正在进行的实验代码改动**
      （并发 Agent 会在跑动中改代码 → 各 batch 的 `code_revision` 不一致 → 聚合会 fail-closed）
- [ ] 新建 output root：`outputs/hermes_native_adamem_formal_20260916_<rev>/`

### A1 冻结 manifest
```bash
.venv/bin/python -m experiments.adamem.hermes_native_formal_cli build-manifest \
    --output-root outputs/hermes_native_adamem_formal_20260916_<rev>
```
- [ ] 产物 `formal_manifest.json` 可被 `audit-manifest` 通过

### A2 物化 + 闸门校验（provider-free，~9 秒）
```bash
.venv/bin/python -m experiments.adamem.hermes_native_formal_cli materialize \
    --manifest <root>/formal_manifest.json --past-bin "$PWD/.venv/bin/past-bench"
.venv/bin/python -m experiments.adamem.hermes_native_formal_cli verify \
    --runs-root <root>/materialization
```
- [ ] `materialize` 返回 `run_identity_count: 156`
- [ ] `verify` 返回 **`accepted: true`、`gated_b2_run_count: 0`、
      `declared_metadata_abstentions: 0`**
      （旧世代实测为 `accepted: false`、`78 gated`、`57 abstentions` —— 这是修复的反向对照）

### A3 正式跑（provider，~4.3–5h，可断点续跑）
```bash
.venv/bin/python -m experiments.adamem.hermes_native_formal_cli run \
    --manifest <root>/formal_manifest.json --past-bin "$PWD/.venv/bin/past-bench"
```
- [ ] 26 family × 2 条件 × 3 replicate 全部 `accepted`
- [ ] **不要**在跑动中修改 `experiments/adamem/*` 或 `src/rsimem/**`（会破坏 revision 一致性）
- [ ] 中断是安全的：已有 `batch_result.json` 且 accepted 的 batch 会被跳过

### A4 闸门契约校验（provider-free）
```bash
.venv/bin/python -m experiments.adamem.hermes_native_formal_cli verify --runs-root <root>/provider_runs
```
- [ ] `accepted: true`；**`not_applicable` 计数必须为 0**（26/26 family 都有真实 update attempt）

### A5 聚合
```bash
.venv/bin/python -m experiments.adamem.hermes_native_formal_cli aggregate \
    --manifest <root>/formal_manifest.json
```
- [ ] 聚合以 **replicate 而非 family** 计算不确定性
- [ ] 报告 update / abstain 分布与成本

### A6 填入主表
- [ ] 用 `experiments/analysis/main_table.py` 的聚合口径产出该行（**注意**：其输入需要
      per-task per-replicate 分数；若原生路线产物结构不同，需给 `main_table.py` 加一个
      对应 loader —— 参照 `load_hermes_native` / `load_adamem_aggregate` 的写法，
      并加测试冻结新行数值）

### A 执行记录

| 步骤 | 结果 | 时间 |
| --- | --- | --- |
| A1 冻结 manifest | ✅ digest `89e0be8f25aef2dc2066c4659cca6b54182759fcd4b6a717f9a58b808e1987c6`，26 family / 2 条件 / 3 replicate，revision `06835ad`（**dirty**） | 2026-09-16 |
| A1 复查 | ✅ `audit-manifest` accepted | 同上 |
| A2 物化 | ✅ `run_identity_count: 156`，耗时 **8.7 秒**（provider-free） | 同上 |
| A2 闸门校验 | ✅ `accepted: true`、`gated_b2_run_count: 0`、`declared_metadata_abstentions: 0` | 同上 |

产物：`outputs/hermes_native_adamem_formal_20260916_06835ad_preflight/`（8.0 MB，`outputs/` 已 gitignore）。

⚠️ **这是 preflight，不是正式 run。** 因为冻结时工作树是 `dirty`，不构成可引用的 revision。
**正式的 A1 必须在代码冻结（提交）后重做一次**，再跑 A3。

### A0.1 ⚠️ 执行中发现一个 provenance 缺陷：**revision 校验是循环的**

```
formal_manifest.code_revision
  → run_formal_suite（读 manifest）
  → run_replicate_batch(code_revision=...)
  → run_trajectory → 写进 run_manifest.json
                              ↓
聚合 _run_record：run_manifest["code_revision"] != formal_manifest["code_revision"] → raise
```

**它拿 manifest 与"它自己传下去的值"比，从不与实时 git 状态比**
（`hermes_native_formal_aggregate.py::_run_record`；`replicate_batch.py:64` 的 `code_revision`
是入参而非计算值）。后果：

- **dirty tree 检测不到**（本次 preflight 就是 `working_tree: dirty`）；
- **跑动中改代码检测不到** —— 记录仍写 manifest 当初的值，聚合照样通过；
- ⇒ 我们声称的 fail-closed provenance 在这条边上**其实是信任而非校验**。

**建议修法（不破坏已冻结 artifact）**：**新增**一个 `observed_code_revision` 字段，
在 batch 启动时**实时**读 git 状态并写入；聚合校验它、保留 `code_revision` 作为"声明值"。
两者不一致即判为 provenance 失败。**不要**改动 `code_revision` 的现有语义
（冻结产物与既有测试依赖它）。

**归属**：`experiments/adamem/*` + `experiments/replicate_batch.py` 属主线区域，
**动之前须在 `docs/agent_coordination.md` 登记**。

### A 验收
- [ ] 主表 L2 `HermesNative + AdaMem` 行有数（当前为空）
- [ ] `verify` 双向对照通过（新世代 accepted / 旧世代 rejected）
- [ ] 产物路径与 revision 记入 `docs/current_experiment_results.md`

---

## 3. 轨 B：架构完善

**核心认识（2026-09-16）**：**把方法接入的工作，就是框架的实现工作。**
四个 thin component 的**操作空间与证据字段已经写好**（
`component_policy.py` 的 `_THIN_COMPONENT_OPERATIONS` / `_THIN_EVIDENCE_FIELDS`），
缺的只是 **policy hook**。提升为可更新 = **契约 + capability 翻转 + 运行时 hook**。

### B1 layer 1：把 thin component 提升为可更新

**B1.0 通用机制（每个 component 都是同一套动作）**
- [ ] `MemoryComponent` 的 action space：新增该 component 的 `ACTIONS_BY_COMPONENT` 式封闭声明
      （`component_policy.py:178` 目前只允许 extraction / persistence）
- [ ] `ComponentPolicy.__post_init__` 放开该 component
- [ ] `reference_component_capabilities()` 把该 component 的 `update_capable` 从 `False` 翻成 `True`，
      并替换 `observation_only_policy_hook_unavailable` 这个 reason code
      （`component_policy.py:289-295`）
- [ ] 实现该 component 的**运行时 hook**（参照 extraction 的提示词钩子
      `hermes.py:1080-1081`）
- [ ] 契约校验：声明能力必须与 `ComponentCapabilityRegistry` 一致
- [ ] 测试：capability 声明 + hook 生效 + **未声明动作一律 reject（fail-closed）**

**⭐ B1.1 + B1.2 优先做 `retrieval` + `exposure`（杠杆最高）**
- [ ] `retrieval`：`OBSERVE / QUERY / ROUTE` + hook
- [ ] `exposure`：`OBSERVE / SELECT / RENDER` + hook
- **理由**：**一次解锁 `EvolveMem` + `EvolveLab` 的 14 个算子 = 15 个方法**；
  且它们是**数据级**接缝（一个配置 dict / 一个选择决策），比 extraction 的提示词钩子更容易。
  EvolveMem 自己就证明了这点——它的整个"架构"是一个 42 字段的 config dict。
- [ ] **产出直接支撑轨 B4**：MemQ / Recuris 之外的方法从此可低成本接入

#### B1.1 / B1.2 具体规格（**可实现级**，2026-09-16 补）

**现状（已核实）**：retrieval 与 exposure 的**证据钩子已经存在**，缺的只是 **policy 钩子**——
正好对应 `thin` 声明里的 `policy_hook=False, evidence_hook=True`。

| 位置 | 现状 | 选择逻辑 |
| --- | --- | --- |
| `hermes_integration.py:272 _native_semantic` | 读 `MEMORY.md` / `USER.md` 渲染 | ❌ **全量注入，无 top-k** |
| `hermes_integration.py:285 _native_episodic` | SQLite FTS5 + **`bm25()`**，`ORDER BY rank_score`（`:300`） | ✅ 真检索 |
| `hermes_integration.py:1010-1070` procedural | `all_ids` → `selected` | ✅ 有候选/选中集 |

三处**都已发** `candidate_artifact_ids` / `selected_artifact_ids` 证据，
与 `_THIN_EVIDENCE_FIELDS[RETRIEVAL]` 一致。

**⭐ 关键对应**：EvolveMem 的 42 字段检索配置 θ 正好落在我们这两个 component 上：

| EvolveMem θ | 我们的 component | 操作 |
| --- | --- | --- |
| `k_sem` / `k_kw` / `k_str`（各 [3,30]） | `retrieval` | `QUERY` 的 top-k |
| `fusion` ∈ {sum, rrf, weighted_sum} + `{w_v}` | `retrieval` | `ROUTE` 的融合策略 |
| `max_context` / `B_ctx` | `exposure` | `SELECT` 的注入预算 |
| `answer_style` / verification | `exposure` | `RENDER` 的呈现方式 |

⇒ **这两个 hook 做出来，EvolveMem 就只差"把 θ 序列化成一个 policy artifact"。**
这也是为什么它同时解锁 `EvolveLab` 的 14 个算子（它们都是检索/摄入策略）。

**要做的事（按文件）**

1. **契约层** — `src/rsimem/memory/component_policy.py`
   - [ ] `_COMPONENT_ACTIONS`：把现有 `_THIN_COMPONENT_OPERATIONS` 升级为**受校验的动作空间**
     - `RETRIEVAL: {OBSERVE, QUERY, ROUTE}`；`EXPOSURE: {OBSERVE, SELECT, RENDER}`
   - [ ] `ComponentPolicy.__post_init__` 的 `:177-178` 分支由 `raise` 改为**逐 component 校验**
     （op ⊆ 该 component 的动作空间）；保留 extraction / persistence 的既有校验**不动**
   - [ ] `_require_id` 等既有校验不变

2. **策略体（这是当前缺的一环）** — `ComponentPolicy` 现在只有 `allowed_operations`，
   **没有参数载荷**。extraction 的策略体在 `hermes_adamem_policy.py`（一段提示词），
   所以 retrieval/exposure 需要各自的**内容安全参数体**：
   ```python
   @dataclass(frozen=True, slots=True)
   class RetrievalPolicyBody:      # 只放数值/枚举，禁止任务内容
       k_semantic: int; k_keyword: int; k_structured: int
       fusion: Literal["sum", "rrf", "weighted_sum"]
       weights: tuple[float, ...]
   @dataclass(frozen=True, slots=True)
   class ExposurePolicyBody:
       max_injected_tokens: int; ordering: Literal["rank", "recency", "mixed"]
       render_template_id: str
   ```
   - [ ] 两者都要过与 `_FORBIDDEN_KEYS` 一致的扫描（**注意现有哨兵是按键名过滤，
       实测 `scores`（复数）与裸数字可绕过——见 §A0.2，须一并修**）

3. **运行时钩子** — `src/rsimem/hosts/hermes/hermes_integration.py`
   - [ ] **retrieval**：把 `_native_episodic` 的 `ORDER BY rank_score`（`:300`）与
         （新增的）`LIMIT` 参数化为 policy；`_native_semantic` 的**全量注入改成可配 top-k**
   - [ ] **exposure**：把 `_render_semantic_block` / procedural 注入的**顺序、位置、
         token 预算**参数化为 policy
   - [ ] 两者都沿用现有 evidence 发射点（**不新增证据通道**，只是让选择可被策略影响）

4. **capability 翻转** — `reference_component_capabilities()`（`:285-305`）
   - [ ] 把 retrieval / exposure 的 `ComponentCapability(... policy_hook=False ...)`
         翻成 `True`，reason code 由 `observation_only_policy_hook_unavailable` 改为 `supported`
   - [ ] 注意既有不变量：`policy_hook=True` 要求 `evidence_hook=True` 且 `operations` 非空
         （`:257-260`）——两处都已满足

5. **测试**（每项都要）
   - [ ] 动作空间：retrieval 声明 `ADD` → **reject**
   - [ ] 策略体：含任务内容的参数体 → **reject**（content-safe）
   - [ ] 钩子生效：给定 policy → 检索 top-k / 注入预算**真的变了**
   - [ ] 缺省行为：无 policy 时 == 现状（**回归保护**，防止改动现有基线）
   - [ ] capability：翻转后 `require(...)` 不再 fail-closed

**产出即解锁**：`EvolveMem`（只差 θ 序列化）+ `EvolveLab` 14 个算子（共用同一对 hook）

**B1.3 `organization`**（为 Recuris 铺路）
- [ ] `OBSERVE / CONSOLIDATE` + hook

**B1.4 `use`**
- [ ] `OBSERVE / ATTRIBUTE` + hook

**B1.5 `persistence` 在原生路线可更新**（为 MemQ 铺路）
- [ ] 目前是 `native_persistence_policy_hook_unavailable`（:`303`）；解掉它
- [ ] **不改** native memory tool 作为唯一 writer 的前提，除非有明确设计

### B2 layer 2：campaign lifecycle

**B2.1 `CampaignLedger`（缺口 D）** —— 一次产出 layer 2 的主体
- [ ] `UpdateAttempt` 契约（`attempt_key / signature / decision / decision_evidence /
      observed_delta / cost / identity`），见 `docs/layer2_architecture.md` §2.1
- [ ] `blocked_keys` 封禁机制
- [ ] `lessons` 的 **content-safe 边界**（可能携带任务内容；须声明 evidence plane 并过
      `_FORBIDDEN_KEYS` 扫描）
- [ ] 产出点：每轮 update attempt 落盘

**B2.2 `MemoryCreationProvenance`（缺口 B）** —— 为 MemQ 铺路
- [ ] 契约（`created_artifact_id / visible_artifact_ids / observed_at_event / identity / edge_digest`）
- [ ] 产出点：`semantic_loop` / `live_writeback` 在 ADD 时从 stage 4 检索证据取 `visible_artifact_ids`
- [ ] **必须持久化，不淘汰**（MemQ 用 FIFO 上限 10000；我们要求完整）
- [ ] audit 校验边的完整性

**B2.3 `ResourceSample`（缺口 C）**
- [ ] 契约 + 从现有 `usage_accounting` 升格为可供 updater 消费的通道
- [ ] **先定 evidence plane**（现有 `evidence_planes.py` 只允许 3×2 的 plane×source 组合）

**B2.4 信息闭合 fail-closed 审计**（F 阶梯的对偶）
- [ ] `InformationRequirement`（`feedback_level` + `required_channels`）
- [ ] `audit_information_closure`：`required ⊄ supplied` → **拒绝出结果**，绝不静默降级
- **依据**：MemQ 缺 F4 时 `compute_bellman_td_and_accumulate` **静默产零边**，方法退化成
  单步 EMA 而"看起来跑过了"
- [ ] 每次 run 记录 `supplied_channels`（**不得改变 `request_digest`**）

**B2.5 验收决策可替换槽位**（约束 1.4 的落地）
- [x] `AcceptanceRule` 接口 + `NoGate` / `FixedThreshold` / `M1NoHeadroom` / `M2CalibratedLCB`
      （**已实现**，`src/rsimem/campaign/acceptance.py`，含 `uses_candidate_outcome` 可部署性标记）
- [ ] 每个方法适配器暴露"可摘的门"：AdaMem/MemQ 是"加门"，Recuris 是"换门"

### B3 词汇表统一（`lifecycle_design_v2.md` §2.1）
- [ ] 现有三套互不对齐的 6 元词汇表：`MemoryComponent` / `PolicyLayer` / `MemoryHookPoint`
- [ ] **必须先出迁移方案与测试基线**
- [ ] 决定：重命名 vs 保留旧名做别名（影响已冻结 artifact 的可读性）

### B4 三个方法适配器（MemEvolve 暂缓）

| 方法 | 挂哪个 component | 额外要建 | 门 |
| --- | --- | --- | --- |
| **AdaMem** | `extraction` ✅ 已有 | — | **无门** → 我们加 |
| **MemQ** | `persistence`（B1.5） | **缺口 B**（B2.2） | **无门** → 我们加 |
| **Recuris** | `organization`（B1.3） | **缺口 D**（B2.1） | 固定 bootstrap+`reg_cap` → **替换** |

- [ ] 每个适配器：把更新算子挂进 component policy + **暴露可摘的验收槽位**
- [ ] 每个适配器：声明 `InformationRequirement`（B2.4）
- [ ] 每个适配器：在 PAST-Bench 26 family 上产出 Near/Far 分数
- **⚠️ 注意**：**不移植方法的完整 pipeline，只实现它的更新算子**。
  这是 RSIMem 的主张——方法插进 component 槽位。

---

## 4. 排期建议（26 天）

| 阶段 | 内容 | 天数 |
| --- | --- | --- |
| 第 1 周（9/16–9/22） | **A0–A5 跑通 AdaMem**（后台）+ **B1.0/B1.1/B1.2** retrieval+exposure hook | 7 |
| 第 2 周（9/23–9/29） | **B2.2 + B1.5 → MemQ 适配**；**B2.1 + B1.3 → Recuris 适配** | 7 |
| 第 3 周（9/30–10/6） | **B2.4 信息闭合审计 + B3 词汇表**；L3 形态定案并实现 | 7 |
| 第 4 周（10/7–10/12） | 补齐 L3 行、主表定稿、**写作** | 6 |

**⚠️ 关键提醒**：**瓶颈是写作不是算力**（历史同类跑 4.3h）。
第 4 周才动笔太晚 —— **建议从第 1 周就把实验记录写成论文草稿的素材**
（§3.7 的实证、peeking 分解、全领域不记账这三块已经可以写了）。

---

## 5. 明确不做

- `MemEvolve` 接入（**暂缓，未决定**）
- `MemPro` / `ALMA` / `MemCoE` / `Janus`
- 纯记忆方法（mem0 等）作为新实验臂
- 删除 `mem0_flat`（承重墙；退役计划见 `docs/mem0_retirement_plan.md` 阶段 2）

---

## 6. 未决（需要拍板）

1. **L3（我们的方法）形态** —— 按用户指示留到 RSI 方法跑完后决定
   （候选见 `docs/l3_thesis_options.md`）。**但 B2.5 的"门可摘"必须现在做。**
2. **`ResourceSample` 属于哪个 evidence plane**
3. **`lessons` 的 content-safe 边界**
4. **词汇表统一：重命名 vs 别名**
5. **主表是否撤掉旧 mem0 两行**（数据保留，只影响表）
