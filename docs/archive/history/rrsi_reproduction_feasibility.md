> 历史文档，保留整理前的研究记录。文中的状态、代码路径和结果应按当时版本理解。
> 完整上下文与原始相对链接见 [整理前的版本](https://github.com/Ylr9933/RISE/blob/71310c4e68c65a21904f631b1fc31909967d03ac/docs/rrsi_reproduction_feasibility.md)。

# RRSI 复现可行性核查

核查时间：2026-09-25。目的：判断"复现 RRSI 并用它做增益来源分解"这条路是否通。
每条结论都附证据出处。

---

## 1. 代码：开源，无保留

| 项 | 结论 | 证据 |
| --- | --- | --- |
| 仓库 | `github.com/google-research/rrsi`，本地已 clone 到 `Study/RRSI` | `git log` 3 个 commit，最新 `e4d1a7a` |
| 许可证 | Apache 2.0 | `LICENSE` |
| 搜索核 | **3,101 行**（`rrsi/*.py` + `rrsi.py`） | `wc -l` |
| H₀ harness | **已 vendored**：`third_party/harbor_terminus2/`（`harbor_terminus2:AgentHarness`） | `domains/coding/README.md` |
| 其余 third_party | 10,950 行（archipelago 等） | `wc -l` |
| 论文↔代码对照 | README 有完整表格（每个公式 → 文件:函数） | `README.md` "Method to code" |

**没有缺失关键文件。** `domains/coding/data/tb21_tasks.txt`（89 个任务清单）也在。

## 2. 三个必须知道的复现偏差

### 2.1 搜索角色硬绑定 Vertex AI（必须改代码）

`rrsi/llm.py:33-40`：

```python
from anthropic import AnthropicVertex
if not _PROJECTS:
    raise RuntimeError("set RRSI_VERTEX_PROJECTS to a comma-separated list of GCP "
                       "projects with Claude on Vertex AI enabled")
```

README 说"any LiteLLM model string works"，**那只对 frozen policy 成立**。proposer / analyst / critic
三个搜索角色走 `AnthropicVertex`，`MODEL = "claude-opus-4-8"`。

**我们没有 GCP/Vertex 项目 ⇒ 不改代码一行都跑不起来。** 改动本身很小（替换 `_client_for` 的返回），
但这是**必须披露的实验偏差**：搜索质量取决于替换成哪个模型，而论文里 "same frozen policy" 是所有对比的前提。

### 2.2 四个 baseline 是作者自己重实现的

`rrsi_clean.txt:411-415`：对比 Meta-Harness、AHE、TTHE、HarnessX 四个方法，
*"All the baselines start from the same H₀ and share the frozen policy, the evolve set and the candidate budget."*

⇒ 复现他们的协议实现 = 白得一个 baseline 库（这四篇的原始代码各自独立、协议不同）。

### 2.3 baseline 只在 OOD 上分得开

`rrsi_clean.txt:435-443`：

> *"Every one of them works well on evolve set. The performance on in-distribution held-out split is quite similar.
> **The separation appears out of distribution, and there the ranking inverts.** Meta-Harness ... adds 0.9 points
> to the out-of-distribution average; HarnessX lands on the base one; AHE and TTHE finish below the harness they
> started from, TTHE by 1.7 points."*

⇒ **想看出方法差别，必须跑 OOD。** 这是工作量的真实来源，不能省。

## 3. 现状：模型替换已实测通过

没有 Claude 可用。实际可用的端点（`probe_endpoints.py` 实测）：

| 端点 | 模型数 | 可用模型 |
| --- | --- | --- |
| `coding.tu-zi.com/v1` | 45 | **`gpt-6-luna`**、`gpt-5.6-terra`、`gpt-5.6-sol`、`gpt-5.6-luna`、`gpt-5.5`、`gpt-5.3-codex` 等 |
| `kuaipao.ai/v1` | 24 | `gpt-5.6-sol`、`gpt-5.6-terra`（**无 `gpt-6-luna`**） |
| `api.deepseek.com` | 2 | **`deepseek-flash`**、`deepseek-v4-pro` |
| `dmxapi.cn/v1` | — | 401 失效 |

**选型：搜索角色 = `gpt-6-luna`（tu-zi），frozen policy = `deepseek-flash`。**

`probe_model.py` 按 RRSI 真实的调用形状实测（45,000 字符 prompt + `json_only` + `extract_json` + `json.loads`）：

| 模型 | max_tokens | 延迟 | JSON 可解析 | 返回键 | 缓存 |
| --- | --- | --- | --- | --- | --- |
| `gpt-6-luna` | 4096 | 5.0s | ✅ | `component` / `diff` / `hypothesis` | — |
| `gpt-6-luna` | **20000** | **14.6s** | ✅ | 同上 | cached 9984 |
| `gpt-5.6-terra` | 4096 | 6.3s | ✅ | 同上 | cached 3840 |
| `gpt-5.6-terra` | 20000 | 42.8s | ✅ | 同上 | — |

三项硬要求全部满足：**长 prompt、`max_tokens=20000`、JSON 输出**。`gpt-6-luna` 在 20k 档比 terra
**快约 3 倍**，且端点支持前缀缓存（RRSI 的 `cache_prefix` 设计能生效）。

`rrsi.llm.generate` 的调用面很窄——只用 `messages.create(model, max_tokens, messages, system)`，
外加一个 Anthropic 特有的 `cache_control: {"type": "ephemeral"}`。**替换成本低。**

## 4. 运行环境

| 项 | 状态 |
| --- | --- |
| Python | 3.12.4（`anthropic` 已装、`litellm` 已装） |
| Docker | 29.2.1，用户在 `docker` 组，当前 9 个容器 |
| Harbor | **0.1.45 已存在**：editable 装在 `/mnt/8t/wcx/anaconda3/envs/harbor`，源码 `/mnt/20t/wcx/code/skillnetgym/harbor-main` ⇒ 满足 `harbor>=0.18`，**不必新建 `domains/coding/.venv`** |
| Harbor CLI | `python -m harbor.cli.main datasets {list,download}` |
| `hub.harborframework.com` | 200 可达 |
| `github.com` | curl 失败（但 `web_fetch` 可访问；harbor 数据集走 registry 不走 github） |

### 4.1 Registry 阻塞已解除（两个独立问题）

初次运行 `harbor datasets list` 报 `ConnectError: [Errno 104] Connection reset by peer`。
诊断后发现是**两个问题叠在一起**：

**问题（a）：harbor 的 httpx 拉不动 registry。**
`DEFAULT_REGISTRY_URL = https://raw.githubusercontent.com/laude-institute/harbor/main/registry.json`
（13.6 MB）。同一个 URL，**httpx 每次都连接重置，而 urllib 正常拿到 200 / 13,646,227 bytes**。
所以网络本身可达，是 harbor 侧的下载方式问题。

**问题（b）：即使 registry 能加载，也没有 TB2.1。**
registry 里只有 `terminal-bench @ 2.0`（89 tasks），pin 在
`laude-institute/terminal-bench-2@69671fba...`。**TB2.1 的 28 个修复不在那个 commit 里。**
而 RRSI 请求的是 `-d terminal-bench/terminal-bench-2-1`——`harbor/cli/jobs.py:758-760`
只在遇到 `@` 时才切分 name/version，没有 `@` 就整串当 name，**带 `/` 的名字在 registry 里查不到**。

**解法：自建本地 registry + `--registry-path`。**
harbor 的 `run` 和 `datasets download` 都支持 `--registry-path`，而 RRSI 的
`domains/coding/scripts/run_eval.sh` 会把额外 flag 透传（`EXTRA` 数组），
**所以 RRSI 代码本身一行都不用改**。

`RRSI/make_tb21_registry.py` 生成 `domains/coding/tb21_registry.json`：

- 数据源 `harbor-framework/terminal-bench-2-1`，commit **`7131e4375048a0e408a8fb404b5f499d726b695b`**（默认分支，2026-08-11）
- 任务路径 `tasks/<name>`
- 声明为 `terminal-bench @ 2.1`

**pin 的正确性已验证**：该仓库 `tasks/` 下有且仅有 89 个任务目录，与 RRSI 自带的
`domains/coding/data/tb21_tasks.txt` **排序后逐元素完全相等**（89 == 89，对称差为空）。
脚本每次生成都会重跑这个交叉校验，不一致就退出。

实测结果：

```
$ harbor datasets list --registry-path domains/coding/tb21_registry.json
Using local registry: domains/coding/tb21_registry.json
│ terminal-bench │ 2.1 │ 89 │ Terminal-Bench 2.1 (89 tasks), pinned to the TB2.1 fixes. │
Total: 1 dataset(s) with 89 task(s)
```

⇒ **数据集阻塞解除。** 调用方式：`--registry-path domains/coding/tb21_registry.json -d terminal-bench@2.1`。

⚠️ 残留风险：任务靠 `git clone` 取，本机对 github.com 的 `curl` 曾失败（`web_fetch` 正常），
clone 速度待实测。

## 5. 成本量级

coding 域按论文配置（`domains/coding/rrsi.json`）：`T=20` 轮 × `k=2` candidates × (89 task × 2 trials)：

- baseline 评测：89 × 2 = 178 trials
- 搜索：20 轮 × 3 次完整评测（2 candidate + 1 base）≈ 60 × 178 = **10,680 trials**
- 加 OOD（SWE-bench Verified 500 实例 × 2 臂）

⇒ 单域 **7,000+ 次容器化 trial**，每次一个 Docker + tmux session。这台机器 144 核按 20 并发估约 **3–4 天**
连续算力起步。**三个域就是周级。** 预算不足时应只保留 coding + SWE-bench Verified。

## 6. 已实施：provider 替换 + 一个上游 bug 的修复

`rrsi/llm.py` 已改（第 1 点），并在过程中发现并修复了一个**上游的、与 provider 无关的
正确性 bug**。回归测试：`RRSI/test_extract_json.py`（15 项，全通过）。

### 6.1 provider 替换

- `AnthropicVertex` → `openai.OpenAI(base_url=..., api_key=...)`
- 配置走新环境变量 `RISE_SEARCH_MODEL` / `RISE_SEARCH_BASE_URL` / `RISE_SEARCH_API_KEY`；
  `RRSI_*` 保留为回退，避免未改动的上游运行被静默重定向
- round-robin、`extract_json`、`json_only`、`MAX_TOKENS` 均未改动
- `system` 改为 `{"role": "system"}` 消息；`cache_prefix` 在非 Anthropic 端点上作为
  纯文本前缀（**稳定前缀的意图保留，缓存机制改用 provider 自己的**——这是必须披露的偏差）
- **`generate` 现在校验 `json_only` 结果可解析**，不可解析则重试。这是关键：
  上游把碎片直接返回，调用方的 `json.loads` 在很远的地方才炸——这正是 bug 藏了这么久的原因

### 6.2 发现的上游 bug：`extract_json` 的两处错误

**缺陷一（活捉）**：选起始位置用的是 `min([t.find("{"), t.find("[")])`，即 `{` 和 `[`
中**更靠前**的那个。模型若在对象前写了含方括号的 prose，就会从方括号处切断。

实测用 `gpt-6-luna` 在真实 proposer 提示词下复现：模型输出
`"Looking at step[1], I propose:\n{...}"`，`extract_json` 返回**两个字符**的 `'[1]'`。
更糟的是 `json.loads('[1]')` **会成功**——于是坏值静默通过。

**缺陷二**：截断时用 `rfind("}")` / `rfind("]")` 收尾，**不感知字符串**。当 JSON 在第一个
闭合括号之前就被截断（`{"component": "prompt", "hypothesis": "h"`），`rfind` 只找得到
嵌套在字符串里的括号，或者干脆找不到而放弃。

**修法**：
1. `_first_json_value` 逐个候选位置用 `json.JSONDecoder().raw_decode` 尝试，
   **对象优先于数组**（契约要求对象；且没有启发式能区分"prose 括号"和"真的数组"
   而不重新引入缺陷一）
2. `_repair_truncated` 用字符串感知的单次扫描，跟踪容器栈和"最后一个结构完整的位置"，
   然后按内到外补齐闭括号
3. `generate` 校验可解析性并重试

**明确的取舍（写进测试名）**：因为对象优先，顶层数组 `[{"a": 1, "b": 2}]` 会退化成
它的内层对象。这是**刻意的**——没有任何搜索角色会输出裸数组（`_JSON_SUFFIX` 强制对象），
而修掉它就要重新引入缺陷一。

**为什么要单独记这一条**：这不是我们引入的问题，但它**会影响任何基于 RRSI 的结果复现**。
我们的修改以 `RISE modification` 注释块标注在源码里，论文中必须披露。

### 6.3 实时验证

```
$ python3 -m rrsi.llm            # 上游自带的 selftest
OK

$ generate(json_only=True, cache_prefix=<45k chars>, max_tokens=4000)
call 1:  10.5s  keys=['component', 'diff', 'hypothesis']
call 2:  10.8s  keys=['component', 'diff', 'hypothesis']
```

⚠️ 观察：模型声明的 `component` 常不在 RRSI 的 `K` 里（实测出现
`harness prompt construction`、`harness_input_normalization`）。
`rrsi/components.py:normalize()` 会用 `classify_diff()` 从 diff 恢复，
所以**这是设计内行为**，不是缺陷——但它意味着 **`component` 标签主要由启发式决定，
而非模型声明**。这对我们后续的 `Rule locus` 测量是个重要前提：标签的可信度取决于
`classify_diff` 的正则，不取决于模型。

## 7. 为接非 Vertex 模型必须改的四个点

| # | 位置 | 现状 | 状态 |
| --- | --- | --- | --- |
| 1 | `rrsi/llm.py:33-40` | `from anthropic import AnthropicVertex` + `RRSI_VERTEX_PROJECTS` | ✅ **已改**，见 §6.1 |
| 2 | `domains/coding/scripts/run_eval.sh:37` | `export VERTEXAI_PROJECT="${VERTEXAI_PROJECT:?set VERTEXAI_PROJECT (GCP project for Vertex AI)}"` | ⬜ **不设就立刻报错退出**，必须改 |
| 3 | `domains/coding/rrsi.json:policy_model` | `"vertex_ai/claude-opus-4-8"` | ⬜ 改 `deepseek/deepseek-flash`（+ `api_base` / `api_key`） |
| 4 | `domains/coding/scripts/run_eval.sh:41` | `-d "${DATASET:-terminal-bench/terminal-bench-2-1}"` | ⬜ 改 `-d terminal-bench@2.1` 并加 `--registry-path` |

**好消息**：Terminus-2 通过 `harbor.llms.lite_llm.LiteLLM` 调模型（`terminus_2.py:48`），
所以 frozen policy 可以是任何 LiteLLM 模型字符串，不需要改 harness 本身。

`-m "${MODEL:-vertex_ai/gemini-3.5-flash}"` 也由环境变量 `MODEL` 提供——
`adapter.py:175` 从 `CFG["policy_model"]` 注入，所以改 `rrsi.json` 即可。

⚠️ 但注意 `run_eval.sh` 里 `--agent-kwarg 'llm_kwargs={"num_retries": 10}'` 是**硬编码**的，
要传 `api_base` / `api_key` 得扩展它（或走 LiteLLM 的环境变量约定）。

## 8. 结论

**路是通的，且比预想的便宜**（harbor 现成、provider 已替换并实测通过、搜索核仅 3.1k 行、
数据集已下载到本地）。

必须在论文里披露的偏差：
1. **搜索模型不是 Claude Opus 4.8**（改为 `gpt-6-luna`）—— 最大的一条。
   RRSI 自己的表 3 已证明**搜索策略的强度会影响增益幅度**（Gemini 3.5 Flash 从 64.6 涨到
   78.7，Claude Opus 4.8 只从 74.2 涨到 80.2）
2. **frozen policy 不是 Claude Opus 4.8**（改为 `deepseek-flash`）
3. **砍掉 Harvey LAB / EngDesign 两个域**（预算不足时只保留 coding + SWE-bench Verified）
4. `cache_control` 在 OpenAI 兼容端点上语义不同（实测端点仍返回 `cached_tokens`，
   但与 Anthropic 的 ephemeral cache 不是同一机制）
5. **`extract_json` 的上游 bug 已被我们修复**（§6.2）——这会影响任何基于 RRSI 的复现

下一步（按顺序）：
1. ~~解决 registry~~ —— **已完成**，见 §4.1
2. ~~下载 TB2.1 任务~~ —— **已完成**，89 个任务在 `~/.cache/harbor/tasks`（61 MB）
3. ~~替换 provider（并修掉上游 `extract_json` bug）~~ —— **已完成**，见 §6
4. 改 §7 的第 2、3、4 点，跑通 `python3 rrsi.py --domain coding smoke`
   （`extract-elf` + `fix-git`，各 1 trial）
5. 跑 baseline（89 × k=2 = 178 trials），确认 H₀ 有改进空间且可重复
   （⚠️ **不要拿 74.2 当判据**——那是 Claude Opus 4.8 的成绩，换 `deepseek-flash` 后必然不同。
   可用判据：H₀ 明显低于 100%、有改进空间、且重复测量稳定）
