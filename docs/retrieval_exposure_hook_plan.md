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

### B 类的最终定位：**exposure 的落点在 `_native_*` 的装配处**，不在证据点

- `_capture_native` 产出的 `_HermesSurfaceView` **在 `src/rsimem` 内没有消费者**
  ⇒ **semantic / procedural 的整块注入发生在我们的代码之外**；
- **但内容是在 `_native_semantic`（`:277`，拼 `memory_block`/`user_block`）与
  `_native_procedural`（`:362`，读 skill 内容）里装配的** ⇒
  **`exposure.max_context_chars` / `per_source_quota` 应该在那里生效**（产出时就截断），
  这既是行为性的、又在我们能改的范围里；
- `_native_procedural` **没有 limit 旋钮**（全量 glob `SKILL.md`），其证据里的
  `"limit": 100` 是**硬编码标签、不是真 limit** ⇒ 它不属于 A 类，而是与 semantic 一样
  受 **exposure 预算**约束。

**⇒ step 3 剩余工作**：把 exposure 预算接进 `_native_semantic` / `_native_procedural` 的装配处
（用已有的 `apply_char_budget`），恒等（`max_context_chars is None`）时**不截断** ⇒ 逐字不变；
并补"无 policy == 现状"的对照测试。

**⇒ step 3 的范围澄清（诚实版）**：**retrieval 半边已完成**（我们的代码只拥有那两处检索）；
**exposure 半边需要接在内容装配处**，而不是计划最初写的证据点。
