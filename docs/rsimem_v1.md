# RSIMem v1：面向失败归因的多表面可执行记忆进化

本文档说明 **RSIMem v1** 相对 v0（`AdaMem` / `outcome-lessons` / `doc-routes`）以及 13 项 SOTA Agent 记忆演化系统（ACE、ReasoningBank、Recuris、Hermes+、ALTK-Evolve、MemSkill、SimpleMem、MemP、A-MEM、SIM 等）的机制设计、代码入口、新模型接入方法，以及三阶段实验验证方案。

---

## 1. 从 v0 到 v1：针对 5 大实证根因的系统性升级

| # | v0 实证根因（历史实验复盘） | RSIMem v1 对应模块 | 论文消融开关 |
| --- | --- | --- | --- |
| **1** | **优化槽位与余量错位**：v0 只改 `semantic × extraction`（PAST-Bench `SM` 基线已 `0.96` 饱和），放着 `PC`（`0.53`）、`EP`（`0.56`）、`PG`（`0.69`）不管，还跨表面乱改导致 `EP01` 反降 `-0.159` | **M1 生命周期失败诊断与三路归因路由**（[`diagnosis.py`](../src/rsimem/memory_systems/rsimem_v1/diagnosis.py)）：区分 `storage_failure` / `retrieval_failure` / `memory_quality_failure`，严格路由至 `semantic_rule` / `episodic_cue` / `procedural_skill` / `retrieval_route`，并标记原地 `REFINE` 目标 | `enable_diagnosis`（`--v1-no-diagnosis`） |
| **2** | **记忆形态太虚**：v0 产出抽象散文鸡汤（Jaccard 仅 `0.20`），既解决不了流程漏步也解不了 `tau2` 应用/计算错 | **M2 结构化 Typed 记忆编译器**（[`schema.py`](../src/rsimem/memory_systems/rsimem_v1/schema.py)、[`compiler.py`](../src/rsimem/memory_systems/rsimem_v1/compiler.py)）：单次紧凑 LLM 调用同时输出 **ACE 逐卡归因标签（`helpful/harmful/neutral`）**、**外科手术增量操作（`ADD/REFINE/SUPERSEDE/RETIRE`）**、负触发边界（`negative_trigger`）、实体与 TTL 绑定、SIM 理由/预期效果；`PROCEDURAL_SKILL` 同步投影为 Hermes `SKILL.md`，`EPISODIC_CUE` 严禁抄正文入 `MEMORY.md` | `structured_cards`（`--v1-prose-only`）、`enable_card_tags`（`--v1-no-card-tags`） |
| **3** | **检索随机（`0.00` 命中）+ Pull 失灵（`inject=0`）+ 无脑硬塞致退化** | **M3 触发门控混合检索与选择性推送**（[`retrieval.py`](../src/rsimem/memory_systems/rsimem_v1/retrieval.py)）：自动过滤过期 TTL 临时例外 + 负触发惩罚 + 实体/绑定加权 + 语义/BM25/工具混合打分 + MMR 去重 + A-MEM 1-hop 邻接扩展 + 可选**零 Embedding LLM 目录选择器**（复用同一基础模型）+ 轻量级前置动作护栏（`pre_action_check`） | `enable_gating`、`enable_neg_trigger`、`enable_link_expansion`、`enable_llm_rerank`、`enable_tool_prefetch` |
| **4** | **只增不删（90 条重复）+ 盲提交（`0%` 回滚 → 15–26% 有害更新）** | **M4 语义整合 + 四重提交前验证门 + 逐卡/F4 信用淘汰**（[`consolidation.py`](../src/rsimem/memory_systems/rsimem_v1/consolidation.py)、[`verifier.py`](../src/rsimem/memory_systems/rsimem_v1/verifier.py)）：支持 `ADD/MERGE/REFINE/SUPERSEDE/RETIRE/SKIP`；提交前校验①去实体化与防幻觉 ID、②自召回与负触发自洽检查、③已通过锚点非退化检查、④高信用卡片防覆盖保护；事后按 ACE 逐卡标签更新信用，并沿 `derived_from` 进行 MemQ F4 衰减传播（`gamma=0.5`）与自动淘汰 | `enable_consolidation`、`enable_verify_gate`、`enable_credit_retirement` |

---

## 1.5 SOTA 开源代码库审计对照与吸收清单

RSIMem v1 的第一版实现综合审计了 9 个开源代码仓库与 4 篇近期核心论文的源码细节，只吸收有代码与实证支撑的有效机制，同时主动规避了各系统的源码缺陷：

| 参考系统 | 源码已验证的核心优势（RSIMem v1 吸收） | 源码暴露的缺陷（RSIMem v1 规避） |
| --- | --- | --- |
| **ACE** (`ace-agent/ace`) | 逐条记忆 `helpful/harmful/neutral` 精细归因；增量 Delta 操作防上下文坍塌 | `curator.py` 源码实际只实现了 `ADD`（UPDATE/DELETE 未落地）；无检索门控与验证门；两阶段调用 Token 偏高 |
| **ReasoningBank** (`google-research/reasoning-bank`) | 成功/失败双模式蒸馏；显式「何时**不要**使用」负触发边界（`negative_trigger`） | 仅追加 JSONL 无合并/取代/淘汰；强绑定 VertexAI/Qwen3-8B Embedding |
| **Recuris** (`Gen-Verse/Recuris`) | 写操作边界轻量护栏（`pre_action_check`）；`fingerprint_verify` 真实使用率追踪（`utilization_rate`） | 离线外循环过重；tau2 域依赖手工 oracle 插件与 901 行基准补丁 |
| **Hermes+** (`benchmarks/past-bench/agents/hermes-plus`) | `BINDING` vs `ARCHIVAL` 分层渲染 + `expires_at` 临时例外自动过期 + `entity/supersedes`（使 `Update Δ` 翻倍至 `+0.24`） | 全靠静态硬编码启发式；`Procedural Δ` 倒退 `-0.02`；每轮冗长注入致 Token 成本暴涨 **2.5×** |
| **ALTK-Evolve** (`AgentToolkit/altk-evolve`) | 严格 fail-closed ID 校验（拒绝模型捏造的 `target_id`/`supersedes`）、版本血缘 `revision_history`、高质量空集偏好 | 依赖 Milvus/Postgres/Phoenix 重型外部基础设施；缺少程序性/情景分层 |
| **MemSkill** (`ViktorAxelsen/MemSkill`) | `storage_failure` / `retrieval_failure` / `memory_quality_failure` 三路归因，命中已存在但未召回卡片时改为修复触发词而非重复存储 | 需要 RL 训练控制器与离线批量设计周期 |
| **SimpleMem** (`aiming-lab/SimpleMem`) | 强制消除代词与相对时间歧义（显式 `entity` + ISO 时间戳）；多视角混合检索 | 每次检索需 3–4 次 LLM 调用，延迟与成本过高 |
| **MemP** (`zjunlp/MemP`) | 失败时原地精修已召回流程（`REFINE`）+ 经验低成功率自动淘汰 | 依赖脆弱字符串切分；`validation` 策略丢弃所有失败轨迹 |
| **A-MEM** (`agiresearch/A-mem`) | 写入时自动建立双向相关邻接 `links`，检索时在预算内做 1-hop 扩展 | 每条记忆多次 LLM 调用且整理时重建整库；无失败归因与验证门 |
| **SIM / MemQ / MemEvolve** | SIM 按 `failure_mode` 分组的失败账本（含 `rationale` + `predicted_effect` + 拒绝原因）；MemQ F4 血缘传播（修复其 `gamma=0.0` 静默 bug 为 `gamma=0.5`） | SIM 面向外循环源码且无检索门控；EvolveMem 在评估集偷看标量；MemEvolve 缺少回滚 |

```mermaid
flowchart LR
    T[Episode 执行与过程证据] --> M1[M1 三路归因诊断<br/>Storage / Retrieval / Quality]
    M1 --> M2[M2 单次紧凑编译器<br/>ACE 逐卡标签 + ADD/REFINE/SUPERSEDE/RETIRE + SIM 账本]
    M2 --> M4B[M4b 四重提交前验证门<br/>去实体化 + 负触发自洽 + 自召回 + 锚点非退化]
    M4B -->|拒绝/回滚| LOG[SIM 分组失败账本 + rollback_rate]
    M4B -->|通过| M4A[M4a 语义整合 + A-MEM 双向建链]
    M4A --> STORE[(版本化卡片库 + Hermes SKILL.md 投影)]
    STORE --> M3[M3 TTL/负触发/实体混合检索<br/>+ 1-hop 扩展 / 可选零Embedding目录重排]
    M3 -->|高于阈值| PUSH[Binding/Archival 分层注入 + 轻量 Pre-Action 护栏]
    PUSH --> T
    T -->|ACE 逐卡标签 + F4 传播| CREDIT[信用更新 / utilization_rate / 自动淘汰] --> STORE
```

---

## 2. 零成本自检（换新模型前先跑通）

```bash
# 1. 运行 RSIMem v1 离线端到端 dry-run（对比 v1_full vs v0_degenerate，验证全部 SOTA 机制）
PYTHONPATH=src:. python -m experiments.rsimem_v1.dry_run_v1

# 2. 运行 RSIMem v1 单元测试与架构边界测试（在安装 pytest 的 Python 3.11+ 环境）
.venv/bin/python -m pytest -q tests/components/test_rsimem_v1.py tests/quality/test_architecture_boundaries.py

# 3. 预览 PAST-Bench 实验计划（同时含 baseline_hermes、hermes_plus 强基线、v0_degenerate、v1）
PYTHONPATH=src:. python -m experiments.rsimem_v1.past_v1_launcher \
  --model YOUR_NEW_MODEL \
  --base-url https://your-endpoint/v1 \
  --api-key-env RSIMEM_API_KEY \
  --suite pilot_headroom \
  --variants baseline_hermes,hermes_plus,v0_degenerate,v1 \
  --out-dir outputs/v1_pilot_preview \
  --dry-run
```

---

## 3. 用新模型验证 RSIMem v1 的三阶段实验方案

选定一个新模型（建议先用一个指令遵循与工具调用能力中等偏上、性价比高的模型，如 `Qwen3 / DeepSeek-V3+ / GPT-4.1 / Claude Sonnet / Gemini Flash` 等，全流程固定 `reasoning_effort=low`、温度 `0.0`）后，**按下面三阶段从便宜到贵推进，每过一个门再进入下一阶段**：

### 阶段 1：快速信号验证 Pilot（低成本，约 1–2 小时，决定 v1 是否打赢强基线）

在高余量切片上同时对比 **`baseline_hermes` vs `hermes_plus`（PAST-Bench 官方强基线）vs `v0_degenerate` vs `v1`**：

#### 实验 1A：PAST-Bench 7 族高余量 Pilot（覆盖 4 大原生能力，避开已满分的 `SM01–06`）
包含：`PC01_02`、`PC02_02`、`PC03_01`、`PC04_01`（程序性，原基线 `0.37–0.41`，且 `Hermes+` 曾倒退至 `-0.02`）、`EP01`（情景，`0.48`）、`PG01`（主动检索，`0.66`）、`SM07`（作用域规则迁移，`0.84`）。

```bash
export RSIMEM_API_KEY="你的新模型密钥"

# 一键跑完 baseline_hermes、hermes_plus、v0_degenerate、v1 四个对照（自动带 --compare-no-persistence）
PYTHONPATH=src:. .venv/bin/python -m experiments.rsimem_v1.past_v1_launcher \
  --model YOUR_NEW_MODEL \
  --base-url https://your-endpoint/v1 \
  --api-key-env RSIMEM_API_KEY \
  --suite pilot_headroom \
  --variants baseline_hermes,hermes_plus,v0_degenerate,v1 \
  --replicates 1 \
  --out-dir outputs/stage1_past_pilot

# 可选：测试零 Embedding 语义远迁移模式（复用同一基础模型做目录选择）
# 将 --variants 改为 v1_llm_rerank
```

#### 实验 1B：`tau2-bench` `banking_knowledge`（20 题 held-out，`bm25` 档，已有完整 10%→56%→89% 梯度）

```bash
export TAU2_ROOT=benchmarks/tau2-bench
export TAU2_AGENT_LLM="YOUR_NEW_MODEL"
export TAU2_AGENT_BASE_URL="https://your-endpoint/v1"
export TAU2_AGENT_API_KEY="你的新模型密钥"
export TAU2_USER_LLM="openai/YOUR_USER_MODEL"
export TAU2_USER_BASE_URL="https://your-endpoint/v1"
export TAU2_USER_API_KEY="你的新模型密钥"
export TAU2_RETRIEVAL_CONFIG=bm25
export TAU2_REASONING=low

# 1) Baseline (none) — held-out 20 题
PYTHONPATH=src .venv/bin/python experiments/tau2/arm_run.py \
  --domain banking_knowledge --selection experiments/tau2/splits/banking_from0_v1.json \
  --split final --tasks all --arm base --method none \
  --out outputs/stage1_tau2/base_final.jsonl

# 2) v0 (outcome-lessons L1) — train 20 题 -> held-out 20 题
PYTHONPATH=src .venv/bin/python experiments/tau2/arm_run.py \
  --domain banking_knowledge --selection experiments/tau2/splits/banking_from0_v1.json \
  --split train --tasks 0-19 --arm v0_l1 --method outcome-lessons \
  --channels terminal_outcome,trajectory,canonical_events,update_process_memory \
  --state-dir outputs/stage1_tau2/state_v0 --out outputs/stage1_tau2/v0_train.jsonl
PYTHONPATH=src .venv/bin/python experiments/tau2/arm_run.py \
  --domain banking_knowledge --selection experiments/tau2/splits/banking_from0_v1.json \
  --split final --tasks all --arm v0_l1 --method outcome-lessons --no-update \
  --channels terminal_outcome,trajectory,canonical_events,update_process_memory \
  --state-dir outputs/stage1_tau2/state_v0 --out outputs/stage1_tau2/v0_final.jsonl

# 3) v1 (RSIMem v1 full；若测试零 Embedding 语义远迁移，追加 --v1-llm-rerank)
PYTHONPATH=src .venv/bin/python experiments/tau2/arm_run.py \
  --domain banking_knowledge --selection experiments/tau2/splits/banking_from0_v1.json \
  --split train --tasks 0-19 --arm v1_full --method rsimem-v1 \
  --state-dir outputs/stage1_tau2/state_v1 --out outputs/stage1_tau2/v1_train.jsonl
PYTHONPATH=src .venv/bin/python experiments/tau2/arm_run.py \
  --domain banking_knowledge --selection experiments/tau2/splits/banking_from0_v1.json \
  --split final --tasks all --arm v1_full --method rsimem-v1 --no-update \
  --state-dir outputs/stage1_tau2/state_v1 --out outputs/stage1_tau2/v1_final.jsonl

# 4) 自动配对统计对比（McNemar p-value、胜负对、工具数、总 Token 成本）
PYTHONPATH=src:. python -m experiments.rsimem_v1.compare_v0_v1 \
  --mode tau2 \
  --baseline outputs/stage1_tau2/base_final.jsonl \
  --candidate outputs/stage1_tau2/v1_final.jsonl \
  --baseline-label baseline --candidate-label rsimem_v1
```

#### 阶段 1 过关判据（Go / No-Go）
1. **PAST-Bench 7 族 Pilot**：`v1` 相对 `baseline_hermes` 整体提升 **≥ +5 个百分点**，且在 `PC` 族上显著超越 `hermes_plus`（扭转其 Procedural 倒退），同时 Token 开销显著低于 `hermes_plus` 的 `2.5×`、`EP01` 无 `MEMORY.md` 过存储惩罚。
2. **`tau2 banking`**：`v1` 相对 `baseline` 与 `v0` 在 held-out 20 题上提升 **≥ +10 个百分点**（至少净胜 `+2` 到 `+3` 题），且 `utilization_rate` 高、无无效检索暴涨。
3. **诊断动作**：如果某一项未达标，直接看 `outputs/.../v1_updates.jsonl` 与 `latest_metrics.json` 检查是 `M1 路由`、`M2 卡片质量`、`M3 召回（可开启 --v1-llm-rerank 或接入 --v1-embedding-model）` 还是模型执行本身，先针对性迭代再进阶段 2。

---

### 阶段 2：核心组件消融实验（对应论文 Ablation Table）

| 消融臂 | PAST-Bench variant | tau2 CLI 参数 | 验证的贡献 |
| --- | --- | --- | --- |
| **RSIMem v1 (Full)** | `v1` | `--method rsimem-v1` | 完整系统 |
| **+ Zero-Embedding LLM Router** | `v1_llm_rerank` | `--v1-llm-rerank` | 零 Embedding 语义远迁移增益与 Token 权衡 |
| **w/o M1 Failure Diagnosis** | `v1_no_diagnosis` | `--v1-no-diagnosis` | 三路失败归因与跨表面路由的收益 |
| **w/o M2 Structured Cards** | `v1_prose_only` | `--v1-prose-only` | 结构化 SOP/校验清单 vs. 散文教训的收益 |
| **w/o ACE Per-Card Tags** | `v1_no_card_tags` | `--v1-no-card-tags` | 逐卡精细归因 vs. 整集连坐归因的收益 |
| **w/o Negative Trigger** | `v1_no_neg_trigger` | `--v1-no-neg-trigger` | 负触发边界防越界误触发的收益 |
| **w/o M3 Trigger Gating** | `v1_no_gating` | `--v1-no-gating` | 相关性阈值门控 + MMR 去重防噪声退化的收益 |
| **w/o M4 Verify & Consolidation** | `v1_no_verify` / `v1_no_consolidation` | `--v1-no-verify --v1-no-consolidation` | 写前整合 + 四重验证门压低有害更新率的收益 |

---

### 阶段 3：ACL 2027 正式主表与跨模型泛化

1. **主模型全量正式跑**：PAST-Bench 全 **26 族 × 3 次重复**（`--suite full_26 --replicates 3`，含 `baseline_hermes`、`hermes_plus`、`v1`）+ `tau2 banking`（`k=3`）+ `tau2 airline`（`k=3`）。
2. **第二模型泛化**：在第二家族模型上复现主表（如强闭源模型 + 开源推理模型各 1 个），验证提点与 Token 效率不依赖单一模型。
3. **强制伴随汇报指标**：任务主分（含 McNemar / bootstrap 置信区间）、有害更新率（harmful update rate）、验证门回滚率（`rollback_rate`）、真实利用率（`utilization_rate`），以及含 compiler/reranker 在内的全生命周期 Token 账本（Pareto 效率）。
