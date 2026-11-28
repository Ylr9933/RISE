# retrieval / exposure policy hook：接线点与实现计划（第 3 件）

Status: ready to implement. 2026-09-16. 所有行号均已核对。
目的：把 `retrieval` 与 `exposure` 两个**薄组件**从"只观测"提升为"可更新"，
**一次解锁 EvolveMem + EvolveLab 的 14 个算子**（它们的动作空间正好落在这两个组件上）。

## 关键发现：选择步骤目前是**恒等占位**

`src/rsimem/hosts/hermes/hermes_integration.py` 里已有 **5 处**同时发出
`candidate_artifact_ids` 与 `selected_artifact_ids`：

| 行 | 产出 | 现状 |
| --- | --- | --- |
| `:400-401` | `_native_semantic` | `selected == candidate`（同一个 `artifact_ids`，**无 top-k，全量注入**） |
| `:441-442` | `_native_episodic` | `selected == candidate` |
| `:612-613` | （第四处） | `selected == candidate` |
| `:772-773` | （第五处） | `selected == candidate` |
| `:1014-1015` | procedural | `selected == candidate`（`all_ids`） |

⇒ **证据钩子已经在发布"决策输入（candidates）"和"当前决策（selected）"，而当前决策就是恒等函数。**
所以接线 = 把 `selected = candidates` 换成 `selected = policy.select(candidates, budget)`，
**默认策略必须逐字复现 `selected = candidates`** —— 这正好就是要求的回归保护"无 policy 时 == 现状"。

## 薄组件声明现状（`src/rsimem/memory/component_policy.py`）

| 行 | 内容 |
| --- | --- |
| `:118` | `_THIN_COMPONENT_OPERATIONS`：四个薄组件各自允许的操作 |
| `:125` | `_THIN_EVIDENCE_FIELDS`：各自的证据字段（**已含** `candidate_artifact_ids`/`selected_artifact_ids`） |
| `:242` | `ComponentCapability.policy_hook: bool` |
| `:255/:257/:262` | 校验：`policy_hook` 为真**必须**同时有 `evidence_hook` 与非空 operations；`fully_wired = policy_hook and evidence_hook` |
| `:289-294` | 构造四个薄 capability：`False, True, "observation_only_policy_hook_unavailable"` ⇒ **证据开、策略关** |
| `:303` | `PERSISTENCE`（native）：`False, True, "native_persistence_policy_hook_unavailable"` |
| `:409` | 消费方：`if capability is None or not capability.evidence_hook or capability.policy_hook:` |

## 实现四步（顺序即依赖）

1. **参数体**：新增 `RetrievalPolicyBody` / `ExposurePolicyBody`（**内容安全**的数据体，不是提示词）
   - retrieval：`top_k_semantic` / `top_k_episodic` / `route`（fusion 权重）/ `min_score`
   - exposure：`max_context_chars` / `per_source_quota` / `render_order`
   - 必须过与 `_FORBIDDEN_KEYS` 一致的内容扫描（沿用本项目既有做法，**不要**从 benchmarks 反向 import）
2. **翻转 capability**：给 `RETRIEVAL` / `EXPOSURE` 设 `policy_hook=True` 并去掉
   `observation_only_policy_hook_unavailable`；同步 `:289` 那个循环（它目前对四个薄组件一视同仁）。
   `:255/:257` 的校验会自动要求 operations 非空——已满足（`:118` 有）。
3. **接线 5 处**：把 `selected = candidates` 改为经策略计算；**默认恒等策略**。
   注意 `:400` 的 semantic 是**全量注入**，所以 top-k 在这里是**真正的新行为**；
   episodic 已有 FTS5+bm25 排序，策略应作用在**已排序结果之上**（截断/配额），不要重排实现。
4. **测试（5 组，缺一不可）**
   - [ ] **无 policy ⇒ 与现状逐字相同**（回归保护；这是验收的硬条件）
   - [ ] policy 生效：`selected ⊂ candidate` 且顺序符合策略
   - [ ] policy body 内容安全：禁用键被拒（fail-closed）
   - [ ] capability 翻转后 `fully_wired` 为真，且 `:409` 的消费方行为一致
   - [ ] `request_digest` 不变（主实验输入不得改变）

## 验收与纪律

- 全量 pytest 零回归 + `compileall` + `git diff --check`；
- **无 policy 时必须逐字等于现状**（这是"新增通道 ≠ 改输出"这条不变量的具体化）；
- 归属：`src/rsimem/memory/component_policy.py`、`src/rsimem/hosts/hermes/hermes_integration.py`。
  ⚠️ 后者是主线热区，动前在 `docs/agent_coordination.md` Log 登记（R5 已列）。

## 为什么这一件优先

- **一次解锁 15 个方法**（EvolveMem 的 42 字段 θ + EvolveLab 的 14 个算子都落在这两个组件）；
- 它的 hook 是**数据级**的（一个配置 dict、一个选择决策），不像 `extraction` 那样要改 agent 行为，**实现风险更低**；
- 且它把"通道"从"只看得见"推进到"可被方法改写"，是 W9 必要性矩阵之外唯一还能扩大方法名册的动作。

---

## 面向 MemQ / Recuris 的取数设计（用户 2026-09-16 指示）

接线时不要只做 top-k。这两个组件的证据字段恰好是外部方法**取数**的落点：

### MemQ 需要的：`provenance_joins`（父子边），目前**有通道、无生产者**

- MemQ 消费 **终局 reward + trajectory + 每次任务的检索集 ID 与 provenance 父子边**
  （`memq/service/memory_service.py:697-803`）；**缺边时
  `compute_bellman_td_and_accumulate` 会静默产出零边**，退化成 γ=0 单步 EMA 而**看起来仍然跑过了**。
- **边从哪里来**：`_THIN_EVIDENCE_FIELDS[ORGANIZATION]` 现有
  `{source_ids, candidate_artifact_ids}` —— **`source_ids` 就是"这条记忆由哪些来源合成"**，
  也就是父子边的原料；`RETRIEVAL` 侧则有 `ranked_artifact_ids` / `selected_artifact_ids`
  （**任务 → 被取用的记忆**这条边）。
- ⇒ **接线时应同时发布两类边**：①写入期（ORGANIZATION：`source_ids` → 新 artifact）
  ②取用期（RETRIEVAL：`query_id/task` → `selected_artifact_ids`）。
  这正是 `provenance_joins` 的生产者，也是把 MemQ 从"必须补缺口 B"变成"可直接接"的关键。

### Recuris 需要的：归因与跨轮台账

- 它的诊断器输入是 matrix(outcome) + trajectories + `failure_details` + `failure_owners`
  + fingerprint ⇒ 需要 **"哪个组件/产物出了问题"** 的定位。
- `RETRIEVAL`/`EXPOSURE` 的 `decision_id`、`query_id`、`source_id` 正是**归因的锚点**；
  保住这些字段（不要为省事合并成单个 id），Recuris 才能把失败落到具体组件。
- 跨轮台账由 `src/rsimem/campaign/ledger.py`（`CampaignLedger`，已完成）承担。

### 因此第 3 步的额外验收

- [x] 接线时**不丢** `query_id` / `source_id` / `decision_id`（归因锚点）；
- [x] **发布 provenance 边**（写入期 + 取用期），使 `provenance_joins` 有真实生产者；
- [x] 边是**内容安全**的（只有 id 与类型，不含记忆正文）；
- [x] 缺边时**不能静默通过**——沿用本项目 fail-closed 原则，宁可报 `information_starved`。
  （MemQ 的静默零边正是我们要避免的反面教材。）

---

## ✅ 已做：provenance 边的生产者（2026-09-17，审计方）

**一处重要更正**：上面推测边要从 `_THIN_EVIDENCE_FIELDS` 的 `source_ids` /
`selected_artifact_ids` 里"采集"。实际读代码后，**两个证据平面早就活着，而且都在落盘**，
根本不需要新建采集点：

| 平面 | 已有实现 | 现场产出点 |
| --- | --- | --- |
| 写入期 | `memory/operation_graph.py`（`OperationSpec.parent_operation_ids` / `MutationEdge` / `OperationGraph` / `materialize_operation_graph`） | `live_writeback.py:695-696` 建 `AppendOnlyOperationEvidenceLog` + `AtomicOperationRecorder`；`hermes_past_bridge.py` 消费 |
| 取用期 | `memory/use_attribution.py`（`MemoryUseEvidence`，含 `retrieval_operation_id` / `retrieved_artifact_ids` / `injection_*` / `downstream_*` / `outcome_*`） | `hermes_past_bridge.py` 的 `JsonMemoryUseEvidenceLog`（`rsimem_memory_use_evidence.jsonl`） |

缺的既不是机制也不是采集，而是**把两半合成一张图、并作为通道值发布**。

**新增** `src/rsimem/memory/provenance_edges.py`（契约 + 产出点）：

- `ProvenanceEdge` / `ProvenanceEdgeKind`（`derivation` / `write_time` / `mutation` /
  `retrieval` / `injection` / `use` / `outcome`）、`ProvenanceOutcome`、`ProvenanceJoinSet`；
- `build_provenance_joins(operation_graph=…, memory_use=…, require=…)`——**唯一**合成入口；
- `JsonProvenanceJoinLog`——落 `rsimem_provenance_joins.jsonl`（与其它证据同级）。
  **边按 ID 去重、单调累积；outcome 按 ID 存多份**（一次 run 有多个被判分的 episode，
  各自一个终局 reward），`for_outcome(id)` 取某一个 episode 的图。
- 边类型**不新造分类**：`derivation` 来自 `parent_operation_ids`，`write_time`/`retrieval`/
  `injection`/`use`/`outcome` 直接按已有 `OperationKind` 映射，`mutation` 来自 `MutationEdge`。
  `NONE` 变异**不产边**（它本就是显式 no-op），失败操作只保留 `derivation` 边。
- **fail-closed**：`require({WRITE_TIME})` 等声明后若该族一条边都没有 → `ProvenanceStarved`，
  而不是交回空图。这直接对着 MemQ"静默零边"的失败模式。

**桥里的接线**（`hermes_past_bridge.py`）：`record_memory_use` 本来就为了 `resolve_memory_use`
materialize 过操作图，现在**复用同一张图**发布边（没有第二次 materialize），
新增构造参数 `provenance_join_path`（可选，默认 `evidence_path` 同级）。
`static_writeback is None` 时**不写文件**（而不是写空文件），消费者声明该通道便会 fail-closed。

**一个必须记住的集成陷阱**：`experiments/adamem/adamem_launcher.py:97` 的 `_trace_paths()`
用 `root.rglob("*.jsonl")` 收集 trace，只按名字排除 `artifacts/` 与 `ledger.jsonl`。
⇒ 新落盘的 `rsimem_provenance_joins.jsonl` **会**被它当作 trace path 收进去。
实测无害：`_trajectory_feedback` 只认 `grading_result` / `message` / `runtime_request` /
`runtime_response`，其它 `type` **静默跳过**，不会抛。但这也意味着**冻结期的 AdaMem 侧
还读不到这条通道**——所以"方法侧真正消费"要等冻结解除后，在 `adamem_runtime` 里
**按文件名显式读取**该文件，并在通道被声明却读不到/为空时 fail-closed。

**验收**：`tests/core/test_provenance_edges.py`（22 项）——两类边、失败/`NONE` 不产边、
多 episode 多 outcome、顺序无关与去重、payload 闭合字段集、`ProvenanceStarved`、
日志幂等与 symlink 拒绝。

---

## 第 2 步（翻 capability）**已试做一次并主动回退**——原因与精确待办

**试做内容**（已回退，代码不在树上）：在 `component_policy.py` 的 `:289` 循环里引入

```python
_POLICY_UPDATABLE_THIN: frozenset[MemoryComponent] = frozenset({
    MemoryComponent.RETRIEVAL, MemoryComponent.EXPOSURE,
})
# 循环内：
updatable = component in _POLICY_UPDATABLE_THIN
... updatable, True, "supported" if updatable else "observation_only_policy_hook_unavailable"
```

**结果**：`tests/core/test_component_policy.py` **恰好 6 个测试失败**，而它们**正是断言旧契约
"薄组件 = 只观测"的契约测试**：

| 行 | 测试 | 失败参数 |
| --- | --- | --- |
| `:150` | `test_thin_component_envelopes_emit_stable_observation_only_evidence` | `retrieval-query`、`exposure-render` |
| `:176` | `test_thin_component_envelopes_fail_closed_for_cross_kind_and_hidden_evidence` | — |
| `:203` | `test_thin_surface_fixture_blocks_cross_surface_component_writes` | `semantic` / `episodic` / `procedural` |

**⇒ 第 2 步必须与测试更新一起做**（这是一次**有意的契约变更**，不是回归）：

- 更新后应表达：**`ORGANIZATION` 与 `USE` 仍是 observation-only；`RETRIEVAL` 与 `EXPOSURE` 变为
  policy-updatable**（`available == policy_hook and evidence_hook` 对这两者变为真）；
- **不要直接删这三个测试**——它们的价值在于 fail-closed 保证（跨 kind、隐藏证据、跨 surface 写入都必须继续被拒），
  其中大部分断言与本次翻转**无关**，只是被参数化一起带红了；
- 建议做法：把那 6 个参数从"observation-only"组里**移出并新增一组**
  "policy-updatable 且仍 fail-closed"的期望，而不是删断言。

**另一处已核实的细节**：`ComponentCapability.reason_code` 默认 `"supported"` 且
`__post_init__` 用 `_require_id` 校验它（`component_policy.py:243-247`）⇒ **不能传 `None`**，
翻转时应显式传 `"supported"`。

**为什么当时回退**：主工作区是对外合并源（主线从 main 合并），不能留红；
而安全更新那三个参数化测试需要完整读遍该文件，当时上下文不足以完成并验证。

---

## 第 2 步的失败现在**分成两类**（第二次核对，2026-09-16）

回退后细读了 `tests/core/test_component_policy.py`，全文件**只有 3 处**
`require_policy_update` 断言（`:173`、`:216`；测试 2 里**没有**）。据此，先前那 6 个失败是**两种不同机制**：

**A 类（可由契约更新解决）——4 个失败**
- `:150` 的 `retrieval-query` / `exposure-render` 两个参数：`:173` 的
  `with pytest.raises(ValueError, match="policy update is fail-closed"): runtime.require_policy_update()`
  在 `policy_hook=True` 后不再抛错。
- `:203` 的三个 kind 参数：`:216` 同一断言。
- **改法**：把期望按组件分流——`ORGANIZATION`/`USE` 仍断言 fail-closed；
  `RETRIEVAL`/`EXPOSURE` 改为断言策略更新**被接受**。

**B 类（机制未明，必须先读运行时）——2 个失败**（`:176` 那个测试）
该测试断言的是**三条 `observe` 错误**（`required identity` / `thin component operation is fail-closed`
/ `forbidden`），**与 `policy_hook` 无关**，却仍然失败 ⇒ **说明
`ComponentObservationRuntime.observe` 在 `policy_hook=True` 时的行为与 `False` 不同**
（最可能是它开始要求/校验 policy 相关字段，于是先抛出了另一个错，导致
`pytest.raises(match=...)` 匹配不上）。

**⇒ 第 2 步的正确顺序**：**先读 `ComponentObservationRuntime`（`observe` / `require_policy_update`
在 `policy_hook` 两种取值下的分叉）**，把 B 类的真实机制搞清楚，再动测试；
否则会照着 A 类的形状去改 B 类，改不对。

**不要**把 `:176` 那三条 `observe` 断言删掉——它们是 fail-closed 的核心覆盖
（跨 kind、隐藏证据、禁用键），与本次翻转无关。

---

## ⛔ 第 2 步的真相：**"薄组件 = 只观测"是三条独立的硬闸门**，不是一条声明

读完 `ComponentObservationRuntime`（就在 `component_policy.py` 里）后，B 类失败的机制完全清楚了：
**这个不变量在三个地方各自强制，翻 capability 会让它们在你预期的地方之外先抛错。**

```python
# ① ComponentEnvelope.__post_init__   (:330-331)
if self.policy_hook:
    raise ValueError("thin component envelope cannot expose a policy hook")

# ② ComponentObservationRuntime.__init__  (:409-410)
if capability is None or not capability.evidence_hook or capability.policy_hook:
    raise ValueError("thin component envelope capability is invalid")

# ③ ComponentObservationRuntime.require_policy_update  (:440-441)
raise ValueError("thin component is observation-only; policy update is fail-closed")
```

而 `reference_thin_component_envelopes()` 会从 capability 派生 envelope 的 `policy_hook`
⇒ **翻 capability 后，envelope 或 runtime 的构造先抛错**，测试根本走不到它自己的
`observe` 断言上 ⇒ 这就是 B 类两个失败的来源（我上一轮猜的"先抛另一个错"得到了证实）。

**⇒ 第 2 步的真实工作量（远超"翻一个 flag + 改测试"）**：

1. **设计"可更新的薄 envelope"**：它现在必须携带 policy 信息。
   **答案已经在手上**：就是 `src/rsimem/memory/selection_policy.py` 里的
   `RetrievalPolicyBody` / `ExposurePolicyBody`（纯数据、内容安全）。
2. **为那两个组件放开闸门 ①②**（`ORGANIZATION`/`USE` 必须继续被 ① ② 拒绝）。
3. **把 ③ 从"永远抛错"改成"对可更新组件真正工作"**（返回/校验一个 policy binding），
   对 `ORGANIZATION`/`USE` 保持 fail-closed。
4. 测试从"一类（薄=只观测）"重构为"两类（只观测 / 可更新但仍 fail-closed）"。

**⇒ 这是一次架构变更，必须一次做完并整体验证**，不能拆成"先翻 flag 再补"——
因为中间的每一步都会让 ①② 抛错（也就是说，**没有"半翻"这个状态**）。

**⚠️ 还有一个前置判断**：本变更触及 `src/rsimem/memory/component_policy.py`，
它参与 campaign 的 `code_revision`。**若主线是从主工作区跑（方案 B），本变更必须等 campaign 结束**；
只有方案 A（冻结 worktree）才允许并行。

---

## 2b 的完整波及面（第三次核对：**多出第三个契约点——审计**）

试做 2b 后全量 **981 passed / 2 failed**，其中一个是我的波及面、另一个是环境回退：

### ① 我的：`audit_component_observations` 是**第三个契约点**

`tests/core/test_component_audit.py:20`
`test_component_audit_accepts_a_known_observation_only_envelope` 对
`reference_thin_component_envelopes()` 断言"**只观测**的 envelope 被接受"。
翻转后 retrieval/exposure 不再是只观测 ⇒ 该断言失效。

⇒ **2b 必须同时更新审计**。要保留的两条规则（不要删）：
- `:28 test_component_audit_rejects_policy_leakage` —— **observation 不得携带 `policy_version`**，
  这条**照旧有效**（它约束的是**证据**，不是 envelope），翻转不应破坏它；
- 审计对 envelope 的规则要从"必须是只观测"改成"**必须与其声明的类别一致**"
  （只观测两件不得带 hook/body；可更新两件必须有 body）。

**⇒ 2b 的完整清单（六项变七项）**：闸门②（runtime 构造）、闸门③（`require_policy_update`）、
`reference_thin_component_envelopes` fixture、翻 capability、
`test_component_policy.py` 的两处契约断言、**`audit_component_observations` 及其测试**、聚焦测试。

**已回退 2b、保留 2a**（树回到 `30c1583` 干净态）：一次原子变更必须把审计一起改完，
而读改审计逻辑已超出当时可安全完成的范围——**盲改正是本 session 一直避免的失败模式**。

### ② 环境的：**campaign 的 bootstrap 把共享 venv 又偷走了**

实测：`.venv/.../__editable___hermes_agent_0_4_0_finder.py` 的 `run_agent`
现在指向 **`/mnt/20t/xubuqiang/Study/RSIMem-r8-d3d395d/...`** ——
因为主线在 worktree 里跑 `past-bench` 时，`runtime/manager.py` 用**相对路径**
`pip install -e agents/hermes-agent` 执行 bootstrap，cwd 是 worktree ⇒ **共享 venv 被改指向 worktree**。

**后果与处置**：
- 他的 campaign：拿到的是他自己的 agent（对他正确）；且 `PYTHONPATH` 本已覆盖，
  所以这次重装对他的**行为没有改变**，只是把 venv 抢走了；
- **主工作区**：`tests/core/test_baseline.py::test_matching_baseline_identity_passes` 变红，
  且**在主工作区跑任何 benchmark 都会 import 他 worktree 的 agent** ⇒
  **campaign 期间不要在主工作区跑 benchmark**；
- **campaign 结束后**：从主工作区重装一次即可复原
  （`cd benchmarks/past-bench/agents/hermes-agent && <repo>/.venv/bin/python -m pip install -e . --no-deps --no-build-isolation`）。

**⇒ 结论：方案 A 只隔离了一半。** 代码靠 `PYTHONPATH` 隔离，**但 venv 是共享的**，
而 worktree 的自动 bootstrap 会把它抢走。彻底解法是**每个 worktree 一个 venv**（那正是
`RSIMem-w2-v3/.venv` 那个空目录原本的用途）。

---

## 第 3 步接线前必须分清：**5 个点不是同一类**（第 8 轮实测）

读了 `hermes_integration.py:368-445` 后确认，5 个点分两类，**用错策略就会做出"只改证据、不改行为"的假接线**：

### A 类：真有候选列表 ⇒ 用 `retrieval` 的 top-k（**会真正改变行为**）

| 点 | 宿主 | 说明 |
| --- | --- | --- |
| `:441` | `_record_native_surface` | `episodic_ids` 由 `view.episodic` 派生，`content_chars` 也由同一列表算 ⇒ **在派生之前截断列表**，证据与注入同时改变；存储侧本来就有 bm25 排序，top-k 前缀是正当策略 |
| `:772` | `search_messages`（agent 侧鸭子类型方法） | 真正的检索入口；**没有我们的调用方可传参** ⇒ 必须读进程级 holder |
| `:1014` | `_record_native_skills` | 同 `:441` 的形状（`all_ids` 由候选列表派生） |

### B 类：整块注入、没有"排序候选"⇒ 该用 `exposure` 的**预算**，不是 top-k

| 点 | 宿主 | 说明 |
| --- | --- | --- |
| `:400` | `_record_native_surface`（semantic） | `artifact_ids` 是**由索引合成的证据 id**，`content_chars` 是整块的字符数；**截断 id 不会改变注入内容** ⇒ 在这里套 top-k 只会得到"证据说截断了、实际全量注入了"的假接线。真正可做的是**内容预算**（`exposure.max_context_chars`），且必须作用在**内容装配处**（`_native_semantic(home)` 的产物被使用的下游），不是在这个证据点 |
| `:612` | `_record_native_prompt_memory` | 待读，形状可能同 B 类 |

**⇒ 第 3 步的正确做法**：
- A 类三处：在**候选列表被用于派生 id/字符数之前**应用 `retrieval`（`top_k_*`），恒等时逐字不变；
- B 类：把 `exposure` 的预算接到**内容装配处**；若那一处不在本文件内，就先只做 A 类，
  并把 B 类作为**显式的未完成项**报出来，**不假装已接**。

**恒等不变式的落实**：A 类用 `truncate_candidates(ids, top_k=None)` ⇒ 返回原序列；
`tuple(view.episodic)[:None]` ⇒ 整个元组 ⇒ 派生的 id 与 `content_chars` **逐字相同**。

---

## ⭐ 第 3 步的正确接法（第 8 轮决定性发现）：**参数化既有 limit，而不是在证据点事后截断**

**先纠正一个会让接线变假的错误定位**：计划里那 5 个行号（`:400`/`:441`/`:612`/`:772`/`:1014`）
**全是证据点，不是决策点**。证据都写在 `_record_native_surface`（`:368`）与
`_record_native_prompt_memory` / `_record_native_skills` 里，而它们**只记录**
`view` 里已经检索好的内容（`view` 由 `_capture_native`（`:493`）装配）。
⇒ **在那里截断 = 证据说截断了、注入却没变**，正是要避免的假接线。

**真正的决策点在** `_native_semantic`（`:272`）/ `_native_episodic`（`:286`）/ `_native_procedural`
这些**构造候选集**的函数里。

### 而且 episodic **已经有 top-k 旋钮**，不需要新造

```python
:124   episodic_limit: int = 5           # HermesEquivalenceProbe 字段，:131 校验为正
:302   LIMIT ?  ← (probe.episodic_query, probe.episodic_limit)   # 真正的 SQL LIMIT
:428   "limit": probe.episodic_limit     # 证据
:896   {"query": ..., "limit": probe.episodic_limit}
:1213  limit=probe.episodic_limit
```

⇒ **`retrieval.top_k_episodic` 的正确落地方式是"构建 probe 时把 `episodic_limit` 设为它"**，
而不是在 `:441` 截断列表。优点：
- **真正改变行为**（改的是 SQL LIMIT ⇒ 检索结果与注入同时变）；
- **不需要改 `_native_episodic`**；
- **恒等 = 既有默认 `5`**，所以"无 policy == 现状"天然成立；
- 注入点只有一处：**probe 的构造处**。

### 同理待查的两处

- `_native_semantic`（`:272`）：**无 limit**（整块注入）⇒ 属 B 类，只能上**内容预算**（exposure）；
- procedural：证据里有硬编码 `"limit": 100` ⇒ 很可能同样有既有 limit 可参数化（待读）。

**⇒ 第 3 步改写为**：找到 probe 的构造处（以及 procedural 的 limit 源），
用 `active_selection_policies()` 驱动它们；`exposure` 的预算接到内容装配处。
**每接一处都要能证明恒等时逐字不变**（现有默认值），而不是靠事后截断来"看起来接上了"。

---

## 第 3 步进度与 B 类的最终定位（第 9 轮）

### 已完成：**两处行为接线**（都由 `_capped_retrieval_limit` 这一条规则驱动）

| 站点 | 接线 | 恒等时的行为 |
| --- | --- | --- |
| `:302` probe 的 episodic 读取 | SQL `LIMIT` 由策略**收窄**（4 个消费点全部改道） | 用 `probe.episodic_limit`（默认 5），逐字不变 |
| `:766` `search_messages`（agent 侧） | 转发前**收窄**调用方给的 `limit`；**调用方没给就不注入** | 原样转发，`limit` 缺失则保持缺失 |

**"只收窄、绝不放宽"** 是刻意的：limit 是**请求方**（宿主的 probe 或 agent 自己）给的，
策略索取更多等于索取别人没提供的东西。这条规则只写在一处（`_capped_retrieval_limit`），
所以两条路径不会各自漂移。

### ⚠️ B 类的定位**已被第 12 轮更正**：exposure 的落点是**候选注入处**，不是 `_native_*`

**我第 9/10 轮写在这里的结论（"接进 `_native_semantic` / `_native_procedural` 的装配处"）是错的**，
第 12 轮接线时按行号核对后发现它会把**比较基线**当成被测面：

| 调用点 | 角色 | 证据 |
| --- | --- | --- |
| `_capture_native(...)` | **基线**（native 参照面） | `:1388` `baseline = _capture_native(home, probe)` |
| `_capture_adapter(...)` | **候选**（adapter 自己的面） | `:1408` `candidate = _capture_adapter(home, probe, collector)` |
| `_surface_checks(baseline, candidate)` | 两者对比 | `:1413` |

⇒ 在 `_native_*`（`_capture_native` 内部）收窄，等于**把基线一起收窄**，
`_surface_checks` 就变成"收窄后的 native"对"未收窄的 adapter"，
**会伪造等价/不等价**；而且在 `native` 模式下候选本身就是 `_capture_native`（`:1410`/`:1412`），
两臂同时被改，实验变量不再单一。**native 参照面必须永远保持原样。**

**真正的注入点 = 7 处 `mark_injected(...)`**，它们既决定"模型看到什么"、又产出注入证据：

| 位置 | 面 | `per_source_quota` 名字 |
| --- | --- | --- |
| `_AdapterPromptMemoryStore.format_for_system_prompt` (`:763`) | system prompt 的 semantic 块 | `memory` / `user` |
| `_ObservedNativeSessionDb.get_messages_as_conversation` (`:947`) | agent 侧会话读取 | `episodic` |
| `_capture_adapter_skills` 的 `skills_list` (`:1200`) | 技能列表 | `skills` |
| `_capture_adapter_skills` 的 `skill_view` (`:1214`) | 技能正文 | `skills` |
| `_capture_adapter` semantic (`:1269`) | 候选 semantic 面 | `memory` / `user` |
| `_capture_adapter` episodic (`:1289`) | 候选 episodic 面 | `episodic` |
| `_capture_adapter` procedural (`:1309`) | 候选 procedural 面 | `skills` |

### ✅ 已完成（第 12 轮）：exposure 半边接线，一条规则 + 证据同步

- **一条规则**：`_exposed_indices(source, sizes)`（`hermes_integration.py:321`）——
  先按 `per_source_quota[source]` 截断，再用**已有的** `apply_char_budget` 花 `max_context_chars`；
  **只删、绝不重排**；`is_identity` 时**原样返回全部下标** ⇒ 无 policy 逐字等于现状。
- **证据必须与曝光一致**：`_exposed_hits(source, hits)`（`:345`）返回真正被曝光的 hit 子集，
  **7 个 `mark_injected` 全部改道它**。若只渲染一部分却按全量记 `INJECTED`，
  证据就会宣称一次**没发生过**的曝光（`mark_injected` 里的 `artifact_ids`/`content_chars` 就是曝光证据）。
- **`per_source_quota` 的四个名字**是 `EXPOSURE_SOURCES = ("memory","user","episodic","skills")`；
  未在 quota 里的源**不被清空**（只受预算约束），未知源**报错**（拼错源名不该静默无效果）。
- **诚实限制**：`max_context_chars` 目前**按站点分别生效**，不是跨源的全局预算——
  全局预算需要一个跨源的花钱顺序，那正是 `ExposurePolicyBody.render_order` 的用途，**尚未消费**。
  把它读成全局预算会高估策略的效果；已写进 `_exposed_indices` 的 docstring。

**step 4 验收（`tests/hosts/test_exposure_policy.py`，20 passed）**——五组：
选择（quota/预算/不重排/未知源）／**证据只报被曝光的 artifact**／
**无 policy 时渲染文本与注入事件逐字不变**／
**装策略后 AdaMem `request_digest` 仍等于冻结钉子 `278d246e…`**（且 feedback builder 不读该策略）／
**结构性守卫**：`mark_injected` 调用数必须与 `_exposed_hits` 调用数匹配（7==7），
新加一个绕过 helper 的注入点会让它变红（已用变异源实测）。

**⚠️ 已注意到的派生影响**：收窄**候选**面会让 `_surface_checks` 报出不等价——
这是**正确的**（收窄臂本就该与 native 不同），不是 bug；
硬条件只在"无 policy"那一侧要求逐字相同。

---

## ⚠️ 第 12 轮的第二个发现：exposure **本来就是两半**，而两半各自读不同的配置

接线时发现树里**早就有**一套 exposure 机器，而且**是活的**：

| 半 | 实现 | 现状 |
| --- | --- | --- |
| **行为半**：决定"渲染什么" | `memory/selection_policy.py` 的 `ExposurePolicyBody`（字符预算 / 每源配额 / 渲染顺序） | 第 12 轮刚接进 `hermes_integration.py` 的 7 个注入点 |
| **证据半**：产出 `decision_id` + 注入回执 | `memory/exposure_policy.py` 的 `DeterministicExposurePolicy`（token 预算 / `max_artifacts` / `mode` / `injection_position`）→ `ExposureDecision` + `InjectionReceipt`（含 `render_fingerprint`） | **已经在桥里跑**：`hermes_past_bridge.py:389` 构造、`:1375-1382` 绑定回执、`:1383` 记入 policy evidence |

**桥是"事后观测"，不是"事前决定"**（`hermes_past_bridge.py:1355-1375`）：
它拿**已经渲染好的 prompt**，用 `hit.artifact.content in prompt` 反查哪些 artifact 出现在里面，
再用 `source_revision` + `prompt_digest` 造一个 `TriggerEvent(event_type="memory_exposure")`，
调用 `self._exposure_policy.decide(exposure_event, artifact_ids)`。

**⇒ 关键点（好消息）**：桥用的是**默认配置**（`max_artifacts=None`、`max_tokens=None`），
所以它的 `decide()` **总是全选**、只做记账。因此我在注入点收窄之后，
桥反查到的 artifact 会**自然变少、回执仍然忠实**——两半不会互相撒谎。

**⇒ 但缺口是真的**：桥记下的 `decision_id` 来自**默认配置**，
**并不能表达真正收窄了这次曝光的那个策略**。也就是说现在"决定"与"记账"读的**不是同一份配置**：

| 问题 | 说明 |
| --- | --- |
| 单位不一致 | 行为半是**字符**（`_SEMANTIC_LIMITS` 是字符、`_render_semantic_block` 报字符），证据半是**token**（`max_tokens`/`artifact_token_counts`）⇒ 不能直接把 `max_context_chars` 塞进 `max_tokens`，那是**谎报单位** |
| 粒度不一致 | 行为半有 `per_source_quota`（按 `memory`/`user`/`episodic`/`skills`），证据半只有全局 `max_artifacts` |
| 配置不同源 | 桥 `:389` 用 `DeterministicExposurePolicy()` 默认构造，**不读** `selection_policy` 的当前 body |

**⇒ 下一步（统一，且必须保住硬条件）**：

1. 让桥的 `decide()` 读**同一个** body（即 `selection_policy` 的当前 `exposure`），
   这样"决定"与"记账"是同一份配置 ⇒ `decision_id` 才配得上 `_THIN_EVIDENCE_FIELDS[EXPOSURE]`
   要求的 `decision_id`/`position`/`token_budget`/`render_identity`；
2. **单位问题必须显式决定**（二选一并写进契约，不要含糊）：
   (a) 引擎增加一个明确命名的**字符**预算字段（推荐，与宿主原生单位一致），或
   (b) 宿主在调用前把字符折算成 token（需要 tokenizer，且会引入新的不确定来源）；
3. **粒度**：把 `per_source_quota` 表达成"按 namespace 的 `max_artifacts`"，
   桥正好是**按 namespace 分别** `decide()` 的（`:1355` 起），所以这个映射是自然的；
4. **硬条件不许破**：恒等策略下**不得新增任何事件/回执**
   （"无 policy == 现状"是逐字节条件，而"多一条 decision 事件"就是破条件）
   ⇒ 规则定为「**只有策略真的收窄了，才产出 decision/receipt**」。

### ✅ 第 15 轮：两半统一已做完（单位问题按「显式字符预算」解决）

- **单位决定（此前挂着的第二个待决点）**：给引擎加了**独立的** `max_chars` / `ExposureDecision.budget_chars`，
  **不把字符塞进 `budget_tokens`**——宿主原生单位是字符（`_SEMANTIC_LIMITS`），token 是另一回事，
  混用就是谎报单位。`decide(...)` 新增 `artifact_char_counts` / `budget_chars`，两个预算**各自独立**约束选择。
- **身份即字节不变（硬条件）**：`budget_chars` **只在被使用时才进入 `extra_identity_payload`**
  ⇒ 所有没有字符预算的既有 decision 的 `decision_id` **一位都不动**（有测试钉死 payload 与 id 都相同）。
- **第三个待决点**：`per_source_quota[namespace]` → `ExposurePolicyConfig.max_artifacts`（桥本来就按 namespace 分别 `decide()`）；
  为表达「配额 = 0（什么都不暴露）」，把 `max_artifacts` 的校验从 `< 1` 放宽到 `< 0`（0 现在合法且有意义；负数仍拒）。
- **桥现在读同一个 body**：新增 `_exposure_config(namespace)`（恒等 ⇒ 返回引擎默认配置，故逐字不变）
  与 `_exposure_char_counts(artifact_ids, retrieved_hits)`（从 hit 的内容长度取成本；
  拿不到就返回 `None`，让引擎**报错**而不是把没施加的预算记成已施加——与 `truncate_candidates` 的
  "a score floor needs scores" 同一条规矩）。
- **一个刻意的取舍（已写进 `_exposure_config` docstring）**：装了 `is_identity` 的 body **在 decision 里不可见**
  （连它自报的 `policy_version` 也不记），因为"装了不收窄的策略不得移动任何 `decision_id`"是硬条件；
  decision 的职责是记录**收窄了**这次曝光的策略。
- **顺手修掉一个真 bug（被测试抓到）**：`bind_injection` 那处原有的**函数内局部 import**
  `DeterministicExposurePolicy` 会遮蔽模块级同名导入，导致函数内更早使用它时 `UnboundLocalError`
  （5 个 host 集成测试立刻变红）⇒ 已删掉那处多余局部 import。
- **验收**：新增 `tests/hosts/test_exposure_policy_unification.py`（**15 passed**）：恒等路径 payload+`decision_id` 逐字相同、
  `budget_chars` 未使用时**不进入身份**、策略版本与两类预算进入 config 与 decision、
  字符预算真的收窄选择、**有预算无成本 ⇒ 报错**、配额 0 ⇒ SKIP 且理由是 `budget_exhausted`、
  装了策略后 `decision_id` 确实改变、回执绑定的是**收窄后**的集合、成本取自 hits 且不可知时返回 `None`。

**以下是我第 12 轮写的原始待办（现已完成，保留作记录）**：

**为什么这一轮不顺手做掉**：第 2 条的单位选择会改证据语义，第 4 条若做错会直接打破 step 4 的硬条件；
半做会产出"看起来统一、实际两套单位"的更坏状态。已把它作为下一步并写明三个待决点。

---

## ✅ 第 16 轮：开关接上了正式入口（此前只有测试能拧）

**问题（由外部审计指出，已核实为真）**：策略机制、五个站点、证据链全都做好了，
但 `set_selection_policies` / `use_selection_policies` **在 `src/` 里一次都没被调用过**
（`grep` 只有定义处；26 处调用全在 `tests/`）。也就是说：**任何一次正式 run 跑的都是恒等策略**，
"检索/曝光可被策略更新"这句话当时只是**能力描述**，不是运行事实。
后果不是数字错，而是——若此刻去做「N 条通道 → 分数」的消融表，表里的差异**不可能**来自策略，
因为策略压根没生效。

**这一轮做了什么**：

1. **配置可声明**：`SelectionPolicies.from_payload({"retrieval": {...}, "exposure": {...}})`。
   **未知字段一律拒绝**（`top_k_episodic_typo` 不会静默退化成恒等——那等于把"全量曝光"标成"已收窄"）。
   任一半可省略；全缺 = 恒等。
2. **run 层接线**：past-bench 的 `rsimem.selection_policy` 配置块 → `HermesPastBenchBridge(selection_policies=...)`。
   即"哪个配置用哪套策略"由 run 层决定，和 `MemorySystemBinding` 同一条原则。
3. **bridge 生命周期内生效**：构造时 `set_selection_policies(...)`，`close()` 时 `reset_selection_policies()`。
   进程级全局是既定设计（五个站点之一是**agent 自己调的鸭子类型方法**，没有我们的调用者可以穿透参数），
   而"一个 bridge = 一个配置的一次会话"正是这个设计成立的前提。**close 必须还原**：
   否则同一进程里的第二次 run 会继承上一次的收窄，把"没声明策略"记成"收窄过"。
4. **证据本来就有**：曝光侧的 `policy_version` / `max_artifacts` / `max_chars` 早已进入
   `ExposurePolicyConfig` 与 decision，检索侧的 `limit` 进入 retrieval 事件——所以**声明了什么、实际收窄到多少，
   在产物里可查**，不需要新增证据面。

**验收**：`tests/hosts/test_selection_policy_activation.py`（**12 passed**）——
payload 往返、缺省即恒等、5 种畸形 payload 全部拒绝、**声明后站点真的变窄**（检索 limit 5→2；曝光 3 条→1 条）、
**无声明时逐字不变**、`close()` 后回到恒等、bridge 上可读到本次声明的 payload。

**仍然没做的（说清楚，避免误解）**：
- 这套只在 **past 路径**上接通；**τ² 路径还没有任何记忆注入点**，所以 τ² 上暂时谈不上检索/曝光策略。
- `fusion_weights`、`render_order`、`top_k_semantic` 三个字段**可解析但尚无可消费的站点**（`render_order`
  的用途是给**全局**字符预算提供跨源顺序，见 `_exposed_indices` 的 docstring）。
