# 插桩透明性：代码级论证（替代 W8 经验对照）

Status: current. 2026-09-16. 用于替代原计划的 W8「`native` vs `native+ledger` 同族跑分必须相同」。

## 为什么改成代码级论证

W8 原设计是**阴性对照**：同一族跑 `native` ×2 + `native+ledger` ×1，分数必须相同。
实测后发现两点，使它性价比很低：

1. **单臂成本被严重低估**。真实速率是 **~12 分钟/episode**（一个 8-episode 族约 1.5–2 小时），
   因为个别模型调用极慢（实测一次 `913 秒 / 73 output tokens`，`retry_count=0`、usage 完整，
   不是重试问题）。三臂要 3–4 小时以上。
2. **经验对照本身偏弱**：单族、单次，即使一致也只能说明"在这个族上没看出扰动"。

而下面这套论证给出的是**结构性结论**（成立与否是确定的，不是统计推断）。

## 结论

> 在 `rsimem_mode="native+ledger"`、且 **`semantic_writeback_mode="disabled"`、未挂 AdaMem 策略**
> 的前提下，插桩对「agent 能看到的东西」是**只写**的：它只往磁盘写证据、往台账记事件，
> **不改变注入给模型的任何输入**，也不可能被当成记忆读回去。

## 证据一：证据文件写在记忆存储之外，且有硬约束

- `evidence_path` 必须落在 `capture_artifacts_dir` 内，否则直接 `ValueError`
  （`benchmarks/past-bench/src/past_bench/runtime/adapters/hermes.py:1093-1102`）。
  默认值为 `capture_dir / "rsimem_memory_events.jsonl"`。
- 其余证据落在 **`<hermes_home>/.rsimem/`** 这个专用子目录：
  `application_opportunity_schemas.jsonl`（`hermes_past_bridge.py:219`）、
  `artifact_set_bindings.jsonl`（`:250`）、`semantic_mutation_receipts.json`，
  以及 `rsimem_opportunities.jsonl` / `rsimem_memory_use_evidence.jsonl`（`:231`/`:236`）。

## 证据二：三个记忆存储**只按固定名字/固定后缀**读，不会扫到证据

`src/rsimem/memory_systems/hermes_native/backends.py`：

| 存储 | 读取方式 |
| --- | --- |
| semantic | `memories_dir / "MEMORY.md"`、`"USER.md"`（`:104-105`）——**精确文件名** |
| procedural | `skills_dir.rglob("SKILL.md")`（`:553`）——**只匹配 `SKILL.md`** |
| episodic | SQLite `state.db` |

全仓库对 hermes home 的目录扫描**只有** `skills_dir` 下找 `SKILL.md`（以及 skill 目录内的文件），
**没有任何代码扫描 `.rsimem/` 或 `capture_artifacts_dir`**。
⇒ **证据文件在结构上不可能被当作记忆读回去。**

## 证据三：能改变模型输入的只有两条通道，前提都不满足

1. **AdaMem 策略提示钩子**：`agent._rsimem_native_semantic_extraction_prompt =
   binding.render_review_prompt()`（`.../adapters/hermes.py:1070`）。
   该赋值来自 AdaMem 策略绑定（`bind_to_hermes_native`），**只在挂了 AdaMem 策略的臂里发生**。
   ⚠️ **更正（原论证漏了一处）**：这个属性还有**第二个赋值点**，在 vendored agent 内部——
   `run_agent.py:1718` 在 agent 自己拉起"后台记忆复盘"子 agent 时，把
   `native_memory_prompt` 拷进那个 `review_agent`（主 agent 侧由 `:1668` 初始化为 `None`）。
   **这一路与 `rsimem_mode` 无关，两个臂里都存在**（它是 Hermes 自己的记忆复盘机制，
   不是我们的插桩引入的）⇒ 它不影响本论证的结论，但说明：**"会改变模型输入的钩子"共三处，
   其中一处属于被测 agent 自身**，我们只拥有/改动其中一处（AdaMem 策略那一处）。
2. **static 语义写回 / 反馈契约**：`static_writeback_config.enabled` 为真时才构造
   `StaticSemanticWritebackRuntime`；且反馈契约非 `DISABLED` 时**强制要求**提供冻结的
   application schema，否则 `ValueError`——注释明说这道闸门是为了防止"缺失 schema 时
   静默重启旧的基准文本解析器、污染 pure-process 平面"（`hermes.py:1136-1147`）。

`native+ledger` 且 `semantic_writeback_mode` 保持默认 `disabled`（`self_evolve.py:150` 允许的
两个取值之一）时，**两条通道都不激活**：桥只写证据、只记录台账事件。

## 仍然需要一行核对（未完成）

确认 `_rsimem_native_semantic_extraction_prompt` **在任何路径下都不会被设成非策略内容**
（即除了 `bind_to_hermes_native` 之外没有第二个赋值点）。这是本论证唯一还没闭合的一环。

## 附：被测 agent 自身也会发起模型调用（对成本与解读都重要）

`run_agent.py:1700-1730` 显示 agent 会为**记忆复盘**另起一个子 agent 跑一次真实对话：
`usage_component="memory_controller"`、`usage_purpose="background_review"`。
两个含义：

1. **成本**：这部分调用与 `rsimem_mode` 无关，但计入每个 episode 的耗时与 token；
   约 12 分钟/episode 里有它的一份（解读 trace 时应按 `usage_purpose` 区分）。
2. **对"记忆系统"边界的含义**：agent 的记忆不止三个存储——它还有一个**主动跑 LLM 复盘**的
   记忆控制器。讨论"native memory 是什么"时必须包含这一层。

## 这条论证支撑什么、不支撑什么

**支撑**：三行对照（no memory / hermes memory / hermes+AdaMem）之间，插桩开关本身不构成混淆变量。
**不支撑**：它**不**证明插桩不影响**性能/成本**（它会多写磁盘、多算生命周期事件），
也不覆盖 `semantic_writeback_mode="static"` 与 AdaMem 策略臂——**那两条恰恰是会改变输入的通路，
必须在各自实验里单独声明**。
