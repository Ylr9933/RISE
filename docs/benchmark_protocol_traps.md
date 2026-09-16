# PAST-Bench 口径陷阱（一手核对，带行号）

Status: current. 2026-09-16. 每条都在本轮实际误导过我们，不是理论风险。

## 1. `provider: openrouter` **不是**"去了 openrouter.com"

`hermes_cli/auth.py:661-673` 的 `resolve_provider(requested="auto")` 优先级：

```
1. auth.json 里的 active_provider（且有有效凭据）
2. 显式 CLI api_key/base_url           -> "openrouter"
3. OPENAI_API_KEY / OPENROUTER_API_KEY -> "openrouter"
4. provider-specific key（GLM/Kimi/MiniMax）-> 该 provider
5. 兜底                                 -> "openrouter"
```

**"openrouter" 是"通用 OpenAI 兼容客户端"的标签**，不是 endpoint。第 2、3 条都指向它，
所以**只要显式传了 `--api-key`/`--base-url`（或设了 `OPENAI_API_KEY`），provider 就会显示 openrouter，
而实际请求发往你给的那个 base_url**。

- 实测反例：只传 `--base-url` 不传 `--api-key` ⇒ 无凭据 ⇒ `http_status: 401` + `provider: openrouter`。
  我据此误判为"provider 选错了"，白跑数轮去 pin provider。
- **正确用法**：`--api-key` 与 `--base-url` **两个都显式传**（主线的 launcher 正是这么做的）。
- 另外：**环境变量传不进 agent 子进程**，所以靠 `OPENAI_API_KEY`/`ZAI_API_KEY` 之类注入无效。

## 2. `turn` 是 host 相关的，hermes 恒为 1

- bench 侧有 turn 循环：`runtime/protocol.py:50 max_turns`、`runner/loop.py:306`、`runner/agent_orchestrator.py:736`。
- **但 hermes 适配器是 one-shot**：`runtime/adapters/hermes.py:677`
  `"Hermes adapter runs in one-shot mode; follow-up turns not supported."`
  ⇒ **bench 只发一次请求**，`total_turns` 恒为 **1**；所有"多轮"发生在 **hermes agent 自己内部**
  （所以一条 episode 里有 3–5 次 `model_call_usage`）。
- **其他 host 也不同**：`agent_zero.py:42` / `nanobot.py:42` / `zeroclaw.py:51` 同为 one-shot；
  `cli_agent.py:135` / `openclaw.py:235` 说 "does not support **bench-managed** follow-up tool turns yet"。

**推论**：①`efficiency_turns` 对我们的 run 是**常数 1**，不携带信息；②它**不可跨 host 比较**；
③**"多轮测量"不是基准提供了而我们会用错，而是基准结构上不提供**（这正是 L 轴必须去第三方框架的理由）。

## 3. per-task 墙钟预算是 **300 秒**，且基准**禁止**用它给慢模型加余量

- 出处是**任务定义字段**：`models/task.py:58 timeout_seconds: int = 300`（`task.environment` 的一部分）。
- `cli.py:3612`（`--task-timeout-override`）原文：
  > **DEBUG ONLY** … Benchmark runs **MUST use the task default** so all agents/models compete on the
  > same wall-time budget; **do not use this flag to give a slower agent more headroom.**

**实测对比（同一套 flag，只有模型不同）**：

| | 旧 run（luna） | 今天（terra） |
| --- | --- | --- |
| `turns` | 1 | 1（hermes 恒为 1，见 §2） |
| 1 turn 内的模型调用 | 3 次 / **7.5 秒** | 4–5 次 / **~300 秒** |
| `efficiency_wall_time_s` | **0.0（未记录）** | 300.7（撞上限） |
| 结局 | 那一轮**自然跑完** | 那一轮**被 300s 砍断** |

⇒ 预算一直没变，**是换模型把它从"永不触发"变成"每任务触发"**。
⇒ **`turns` 无法区分"跑完了"与"被砍了"，只有墙钟能；而旧工件不记录墙钟**——这是"当时看不出问题"的原因。

## 4. 还有另一个 300 秒，别混

`agents/hermes-agent/model_tools.py:113  future.result(timeout=300)` 是**工具调用的 future 超时**，
与 §3 的任务墙钟是**两个独立的时钟**。

## 5. 更早记录、同样要披露的两条

- **PG01–06 被静默排除**在基准头号指标之外（无 baseline bucket，`runner/self_evolve.py:2491-2499`）
  ⇒ 头号数只覆盖 **20/26 族**。
- **shipped config 与 `family.yaml` 不可再生一致**：重生成 215 episode（control 82），
  shipped 是 204（control 71）；10 个族声明了未 ship 的 `C04_control_wrong_mechanism`。引用以 shipped 为准。

## 6. 300s 预算**不是硬杀**：它拦不住一次已经发出的长调用（实测）

同一个 `LEARN_A` episode 的 trace（`native` 臂）事件时间戳：

```
02:50:53.061  runtime_request
03:06:50.515  model_call_usage  dur=913.2s   ┐
03:06:50.515  model_call_usage  dur=  5.0s   │ 五个事件时间戳几乎相同
03:06:50.515  model_call_usage  dur=  5.8s   │ ⇒ 它们是【收尾时一次性落盘】的，
03:06:50.515  model_call_usage  dur=  5.8s   │   timestamp 是写入时刻，不是调用时刻
03:06:50.516  model_call_usage  dur= 19.8s   ┘
03:06:50.544  trace_end
03:06:51.159  grading_result
span first->last = 958.1s        file mtime = 11:06:51 (+08:00) = 03:06:51 UTC ✔ 同一时钟
```

**两条结论**：

1. **两套时钟同源**（trace 用 UTC、文件 mtime 用 +08:00，差正好 8 小时）。
   ⇒ 之前"958s 与 300s 对不上"**不是时钟问题**。
2. **该 episode 实际耗时 958 秒，远超 300 秒预算** ⇒ **300s 不是硬性 kill**。
   它只能在**轮与轮之间**生效：
   - `COLD`：多次快调用 ⇒ agent 在 ~300s 处停止 ⇒ `wall 300.7s`（看起来"撞上限"）；
   - `LEARN_A`：一次 913 秒的调用**中途无法被打断** ⇒ 冲到 958s。

**⚠️ 推论（尚未在代码中验证）**：预算是在轮次边界检查的，因此**单次调用延迟直接决定 episode 是否超预算**。
⇒ 想控制 episode 墙钟，**唯一有效的手段仍是压低单次调用延迟**，而不是调预算数值。

**方法学注意**：`model_call_usage` 的 `timestamp` 是**落盘时刻**，多个事件会挤在同一毫秒。
**不能用它来算调用间隔**；要算调用时刻只能用 `duration_ms` 从后往前推，或读 `trace_end` 的墙钟。
