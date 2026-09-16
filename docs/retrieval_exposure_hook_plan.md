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
