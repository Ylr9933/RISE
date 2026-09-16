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
