# EvolveMem 精读证据表

Status: `[V]` 级证据（全文 + 仓库实读）
Date: `2026-09-15`
来源：`/mnt/20t/xubuqiang/Study/technical_reports&good_paper/EvolveMem.pdf` +
`/mnt/20t/xubuqiang/Study/SimpleMem/EvolveMem/`
定位记号：`P:` = 论文页码/节；`C:` = 仓库 `文件:行`。
**说明**：原始报告由子代理交付；本表保留可复核的事实与定位，去掉叙述。
运行性证据：子代理用 stub LLM 在无 benchmark 数据下**实跑通 2 轮**，产出
`results/round_0/raw_results.jsonl`。

---

## A. 身份

| 项 | 值 | 定位 |
| --- | --- | --- |
| 标题 | EvolveMem: Self-Evolving Memory Architecture via AutoResearch for LLM Agents | P:1 |
| 作者 | Jiaqi Liu, Xinyu Ye, Peng Xia, Zeyu Zheng, Cihang Xie, Mingyu Ding, Huaxiu Yao | P:1 |
| 单位 | UNC-Chapel Hill, UC Berkeley, UCSC | P:1 |
| ID | `arXiv:2605.13941v1 [cs.LG] 13 May 2026` | P:1 |
| Venue | PDF 只写 "Preprint"；README badge 声称 NeurIPS 2026，**PDF 无法证实** | P:1 / `EvolveMem/README.md:13` |

**⚠️ `SimpleMem` 与 `EvolveMem` 是两篇不同论文、同一个仓库。** SimpleMem 是 EvolveMem 自己的
参考文献 [13]（`arXiv:2601.02553`，P:10）；`EvolveMem/README.md:6` 原文：
*"Extending [SimpleMem] with self-evolving retrieval infrastructure"*。作者重叠 6/7。
EvolveMem 的代码是**由 EvolveMem 作者本人** commit 进 SimpleMem 仓库的
（`094027e` by `Jiaqi Liu <jqliu@cs.unc.edu>`、`a9b0b91` by `xinyuyee`）。
上游 clone URL 是 `github.com/aiming-lab/SimpleMem`（P:1）——本地是 fork `Xubqpanda/SimpleMem`。
仓库里还寄居第三篇论文 Omni-SimpleMem（P:10 ref [12]）。

**`EvolveMem/` 内容**：34 个 `.py` / 17,450 行 + README + requirements。**真实现，非桩。**
内部含**两套**自进化栈：(i) 论文的检索配置循环（`evolution.py` / `diagnosis.py` /
`multi_retriever.py` / `benchmarks/`）；(ii) 未文档化的 `MemoryPolicyState` 自动升级栈
（`self_upgrade.py` / `promotion.py` / `replay.py` / `candidate.py` / `telemetry.py` …）。
`config.py` 被 commit 描述为 "paper-faithful" 却定义 `memory_max_injected_tokens=800`
（`config.py:21`，属第二套栈），且该 commit 说默认值来自 **"MetaMem 99cd447"**（第三条谱系）。

**可跑性**：34 文件全部可解析（`ast` 验证）。入口 `run_evolution.py` / `run_benchmark.py`。
⚠️ `rank_bm25` 在运行时被 import（`multi_retriever.py:276`）但**不在 requirements 里** → BM25 静默失效。
论文用 `bge-base-en-v1.5` 768 维（P:17 D.2），但 `run_evolution.py:123` 默认
`all-MiniLM-L6-v2`。

---

## B. 更新算子

- **只更新检索配置 θ**（一个检索超参 dataclass，P:5 §3.2，Eq. 2）。次要地可通过定向
  重抽取**增长记忆库**（P:6 Algorithm 1 lines 13-14；P:13-14 Eq. 15）。
- **不更新权重**：论文明确以 LongMem/MemoryLLM "embed long-term knowledge directly into
  model parameters" 作对比（P:4 §2）。仓库无 torch/optimizer。
- **更新表示**：结构化 JSON delta `Δθ_r = {field: new value}`（P:22 F.6），
  元素级 `θ_{r+1} = clamp_Θ(θ_r ⊕ Δθ_r)`（P:6 Eq. 4）。
  代码：`suggest_config_update` 返回新 config（`diagnosis.py:422`），`setattr` 写回
  （`evolution.py:641-648`），`INT_RANGES` 夹取（`diagnosis.py:376, 601-603`）。
- **"架构搜索"的真实范围**：就是该 config 向量（P:14 Table 7）。论文声称诊断 LLM 能提出
  空间外的新参数（P:6 §3.3）并称涌现 3 个维度（P:8 §4.3）；**代码里新维度只被写进 proposal
  文件，不自动生效**（`evolution.py:737-740`）。

---

## C. 反馈通道

**代码里诊断提示实际收到**（`diagnosis.py:871-881`，模板 `diagnosis.py:22`）：
benchmark 名、记忆总数、问题总数、总分、零分计数、当前 config JSON、失败汇总
（分类零分/弃权/错误/缺失关键词/每类弃权·相对日期·冗长改写的签名）、每子类均值+n、
**样本失败**（每类最多 3 个最差的 `question[:90]`/`prediction[:80]`/`reference[:80]`）、
TODO checklist、匹配的 recipe 卡片、**尝试史（最近 12 次：字段 old→new、delta、ACCEPTED/REJECTED）**。

**档位 = F3**（F2 + 记忆系统自身行为的结构化记录：每问分数、`retrieved_count`、
检索视图标签、config 快照、接受/拒绝尝试史、覆盖缺口关键词）。
**不是 F4**：`source` 只是视图标签 `"semantic"/"keyword"/"structured"/"swap"`
（`multi_retriever.py:216`），**没有 memory_id，也没有到抽取事件的 join**。
**论文路径不是 F5**（第二套栈的 `replay.py:291-308` 做离线 baseline-vs-candidate 重放，
属 F5-like，但**不是论文的方法**）。

⚠️ **论文与代码不一致**：检索到的 sources 被记录（`evolution.py:820-836, 1041-1050`）
但**没有进入诊断提示**（`diagnosis.py:769-779` 构造样本时不含它们）。Eq. 14 的
`R(q_j;θ_r)` 被记录，未被消费。

**需要宿主插桩：否。** θ、尝试史、recipe、TODO、覆盖缺口关键词**全由 EvolveMem 自己产出**；
stub 干跑只喂了 `initial_memories` + `qa_pairs`，更新器即正常工作。
宿主需提供**每问的 ground-truth**（grader 输出）。

**token budget：否定。** `B_ctx` 是 *"the maximum number of retrieved memories included in
the context"*（P:5），不是 token；"token-F1" 是**指标**（P:7 Table 2）；论文**无 token 记账**。
仓库里唯一的 `*_tokens` 字段属第二套栈（`policy_store.py:20`、`config.py:21`）。

---

## D. 验收门

**有门，固定阈值，不校准。** `acceptance_threshold: float = 0.003`（`evolution.py:208`）；
收敛 `0.005`（`evolution.py:192`，对应论文 ε=0.005，P:12 Eq. 16）；论文 τ_rev = 0.01（P:16 §C.1）。
**无 CLI 开关暴露它们**（只有 dataclass 默认值）。

**用的证据**：**同一个评测集 Q** 上的平均主指标——论文 Eq. 3 `θ* = argmax F(θ;K,Q)`（P:5-6）；
代码 `delta = overall_f1 - best_f1`（`evolution.py:526`）。
**无独立验证集**（grep validation/holdout 只有无关注释）、**无配对比较、无显著性检验**。
论文说默认*超参*在 "a held-out validation set (2 LoCoMo samples)" 上选（P:17 §E）——
那是调参，**不是每轮的门**。

**拒绝后**：回退 best-so-far 并把该次尝试记入 `attempt_history`，回灌进下一次诊断提示
（`evolution.py:566-577, 613`）。best-so-far 保留并返回（P:6；`evolution.py:546-549`）。
代码额外的停止条件 `max_consec_noaccept=5`（`evolution.py:210, 580-598`）。

⚠️ **两处论文/代码不一致**：① 论文的 explore-on-stagnation 分支（`η_exp`，Algorithm 1
line 9-10）默认**实际被禁用**——`elitist=True` 时 meta-analyzer 提案被跳过
（`evolution.py:694-734`），而 `elitist` 默认 True（`evolution.py:207`）。
② 论文回退到 `f_{r-1}`，代码回退到 best-so-far。

---

## E. 成本

| 论文报告（P:16-17 §D.3） | 值 |
| --- | --- |
| 完整 7 轮演化，1 个 LoCoMo 样本 | 25–35 min 墙钟 |
| 建索引 / QA 评测 / 诊断 | ~5 s / ~15–20 min per 200 Q / ~15 s |
| 单查询检索延迟 | 15 ms；verification 多 1 次 LLM 调用（~2–3 s） |
| 存储 | <5 MB per 1,000 units；150 KB cached memories per LoCoMo sample |

**成本不是一等目标**：目标只有分数（Eq. 3），**无 Pareto / 无时延项**。
`duration_seconds` 逐轮记录（`evolution.py:232`）但**只报告**。
成本只作为散文式 caveat 出现在给 LLM 看的动作空间文档里（`diagnosis.py:145,147,154,158`）。
**无金钱记账**。不需要 GPU（P:17 §E："Apple M-series CPU (no GPU required)"）。

---

## F. 集成面

**最小宿主契约**：`llm_call(messages, max_tokens, temperature) -> str`、
`initial_memories: list[dict]`、`qa_pairs: list[dict]`（含 `question`/`answer`/`category`）
（`evolution.py:402-414`）。**它不读任何宿主 harness 状态。**
若需原始对话：`sessions = list[(session_id, date_str, turns)]`（`benchmarks/base.py:3-9, 50`）。
非内置 benchmark 需实现 `adapter.score(pred, ref, qa)`（抽象，`benchmarks/base.py:73`）。

`simplemem.optimize()` 是**唯一**读宿主状态的路径（`backend.llm_client` `optimize.py:105-128`、
`embedding_model` `:143-147`、`get_all_memories()` `:150-174`），但其 docstring 自述
*"intentionally NOT the paper-faithful entry point"*（`optimize.py:1-18`）。

**官方 benchmark**：LoCoMo / MemBench / LongMemEval（`run_benchmark.py:114,125,134`），
**均未随仓库提供**；两个主数据集公开（P:17 §E）。

**接口面**：EvolveMem = 34 py / 17,450 行。加一个新 benchmark ≈ 1 个 `BenchmarkAdapter`
子类（实现 `load`+`score`，`benchmarks/base.py:67-75`）+ `run_benchmark.py::_load_samples`
一个分支（~108-140）。产出物 = **42 字段的 config dict**（干跑观测到）。

**硬堵点**：① 需 LLM API key（`run_evolution.py:27-28`；论文用 GPT-5.1 抽取/诊断 +
GPT-4o 作答 via Azure，P:17 §E）；② `rank_bm25` 不在 requirements 却在运行时被 import；
③ benchmark 数据须手工获取；④ 仓库根的 `docker-compose.yml` **是给 MCP HTTP server 的**
（端口 8000、JWT/加密 env），**EvolveMem 没有 Dockerfile、未容器化**；
⑤ 论文 §E 自称 "zero required external dependencies beyond the standard library and
SQLite"，与代码及 §D.2 矛盾；⑥ embedder 与论文默认不一致。

---

## G. 对我们的判决

| 项 | 判定 | 依据 |
| --- | --- | --- |
| 可跑 | ✅ | 子代理 stub LLM 实跑通 2 轮 |
| 可接入（信息闭合） | ✅ **F3 已覆盖** | 不需宿主插桩；只需 `llm_call`+memories+qa_pairs+grader |
| 有验收门 | ✅ **固定 δ=0.003** | `evolution.py:208` → **卖点 B 的完美对造组** |
| 成本记账 | ❌ 无 | 成本非一等目标、无 token 记账 |
| **最大问题** | ⚠️ **门在同一个评测集上选**（`delta = overall_f1 - best_f1`，无独立验证集、无配对检验） | `evolution.py:526`；P:5-6 Eq. 3 |

**⇒ 结论：EvolveMem 是本轮唯一值得接入的外部方法**，且它的"同一评测集定门"本身
就是我们可用的方法学批评。代价：每轮 200 次带评分 QA 调用（15–20 min/sample）；
不跑 PAST-Bench，需写 adapter 或把消融搬到 LoCoMo。

**不确定**：本地 fork 的 `EvolveMem/` 是否等于论文的确切代码版本——代码带 `elitist` 门
与尝试史提示通道，而论文未描述；`config.py` 明确来自未命名的 "MetaMem" 谱系。
