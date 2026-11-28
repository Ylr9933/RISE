# RSIMem v1 论文故事与 `deepseek-v4.1-flash-1017-spot` 实验执行手册

本文档面向 **ACL 2027 方法文**，汇总：
1. 最终锁定的论文核心故事与差异化定位；
2. 当前代码就绪度核查（`deepseek-v4.1-flash-1017-spot` 是否能直接开跑及启动前检查项）；
3. **完整方法对比矩阵（必须跑哪些基线、消融与外部 SOTA）**；
4. 针对 `deepseek-v4.1-flash-1017-spot` 定制好的可直接复制执行命令与分阶段 Go/No-Go 判据。

> 机制实现细节与 13 项 SOTA 开源代码审计对照见 [`docs/rsimem_v1.md`](rsimem_v1.md)。

---

## 1. 论文核心故事（ACL 2027 定位）

### 一句话核心主张（Thesis）
> **现有自演化 Agent 记忆系统在真实跨会话/跨任务场景中提点微弱甚至退化，根本原因不是模型不会总结经验，而是它们把记忆演化当成了「无归因、无边界、无验证的平铺文本追加」——跨表面乱改、无作用域过注入、零拦截盲提交、出错后整集连坐。**

**RSIMem** 将 Agent 记忆演化重构为一个闭环可控的 **多表面可执行记忆生命周期（Diagnose → Compile → Verify-Before-Commit → Credit & Retire）**：
1. **先定责再动刀（M1 三路归因 + 四表面路由）**：仅基于部署可见的纯过程证据（严禁隐藏答案/评分器泄漏），先区分 `storage / retrieval / quality` 根因，再路由到 `Semantic Rule`、`Episodic Cue`（只存 `session_search` 检索线索，严禁抄答案进 `MEMORY.md`）、`Procedural Skill`（结构化前置检查 + 步骤 + 校验清单 + Hermes `SKILL.md` 投影）或 `Retrieval Route`。
2. **外科手术式带边界编译（M2 单次紧凑编译器）**：单次 LLM 调用同时输出 **ACE 逐卡归因标签（`helpful/harmful/neutral`）** 与 **增量操作（`ADD / REFINE / SUPERSEDE / RETIRE`）**，卡片自带正/负触发边界（`trigger / negative_trigger`）、实体作用域与临时 TTL（`entity / binding / expires_at`）及 SIM 理由/预期。
3. **提交前“CI 回归门禁”（M4b 四重预提交验证门）**：任何候选更新入库前必须通过①去实体化与防幻觉 ID、②自召回与负触发自洽、③历史已通过锚点非退化回归、④高信用卡片防覆盖保护。被拒原因写入分组失败账本防重复踩坑。
4. **门控精准注入 + 事后逐卡问责（M3 + M4a）**：按 TTL 过期、负触发抑制、阈值门控、MMR 去重、A-MEM 1-hop 关联与轻量前置护栏精准激活（可选零 Embedding 同模型目录重排 `v1_llm_rerank`）；事后按逐卡标签更新信用，沿 `derived_from` 进行 MemQ F4 衰减传播（`gamma=0.5`）并自动淘汰连续拉垮卡片。

### 为什么选这套基准组合（避开刷烂的老榜与撞车赛道）
- **甩掉**：已高度内卷的 `tau2-bench` 老域 `retail / airline`，以及赛道错位且撞车 `GCC / ChronoMem` 单会话版本控制的 `LongDS-Bench`。
- **主战场 1（2026-08 蓝海）**：**`PAST-Bench`**（跨会话 4 大原生能力：Memory / Update / Procedural / Proactive Gathering，内置强基线 `Hermes+`）。
- **主战场 2（跨任务/跨会话泛化）**：
  - **第一批快速验证（仓库已通、零接入成本）**：`tau2-bench` 2026-03 新域 **`banking_knowledge`**（700 篇文档，`bm25` 档，10%→56%→89% 清晰梯度）；
  - **正式论文第二主榜（全 2026 蓝海）**：**`MemoryArena`**（ICML 2026, `arXiv:2602.16313`，跨 Session 因果依赖任务流，自带 `Mem0 / Letta / A-Mem / ReasoningBank / GraphRAG` 现成基线）。

---

## 2. 现在能不能直接用 `deepseek-v4.1-flash-1017-spot` 跑？

### ✅ 代码状态：**可以直接跑**
已逐行审计并修复了真机起跑前最容易踩的两个隐蔽坑：
1. **已修复 `hermes-plus` 适配器兼容问题**（[`hermes.py`](../benchmarks/past-bench/src/past_bench/runtime/adapters/hermes.py)）：`agents/hermes-plus` 原本缺少 RSIMem 定制的 `model_usage_callback`、`use_request_executors` 和 `wait_for_background_reviews`，直接跑 `--agent hermes-plus` 会立即报错；现已改为自动检测签名兼容——`hermes-agent` 保持完整请求级 Token 记账，`hermes-plus` 也能零报错直接作为强基线运行。
2. **已加 `reasoning_effort` 400/422 自动回退**（[`compiler.py`](../src/rsimem/memory_systems/rsimem_v1/compiler.py)、[`retrieval.py`](../src/rsimem/memory_systems/rsimem_v1/retrieval.py)）：若你的 `deepseek-v4.1-flash-1017-spot` 网关不接受 `reasoning_effort` 参数返回 HTTP 400/422，编译器与目录重排器会自动剥离该字段重试一次；同时建议在 `tau2` 中显式设置 `TAU2_UPDATER_REASONING=off`。

### ⚙️ 起跑前只需确认的 4 个运行环境前提
1. **Linux + Docker 环境**（跑 `PAST-Bench` 沙盒需要）：
   - 确认已构建 `.venv`（内含 `past-bench`、`pyyaml`、`httpx`、`openai` 等依赖）与 Docker 镜像 `past-bench-agent:latest`（见 [`configs/past_bench_luna_smoke.yaml`](../configs/past_bench_luna_smoke.yaml)）。
   - 如果暂时没有 Docker，可给 `past_v1_launcher` 加 `--no-sandbox` 先测非沙盒或本地模式，但正式实验必须开沙盒保持与 `PAST-Bench` 官方协议一致。
2. **模型网关与密钥**：准备 `deepseek-v4.1-flash-1017-spot` 的 OpenAI 兼容 `BASE_URL` 和 `API_KEY`（放到环境变量 `RSIMEM_API_KEY`）。
3. **是否需要 Embedding API？不需要！** RSIMem v1 默认使用零依赖本地混合检索（词 + char-3gram + BM25 + 实体/工具加权）；若想验证语义远迁移，可直接开 `v1_llm_rerank`（复用同一个 `deepseek-v4.1-flash-1017-spot` 做目录选卡，依然无需单独配 Embedding API）。
4. **`tau2 banking_knowledge` 的用户模拟器**：需要一个稳定的 User LLM（如 `TAU2_USER_LLM`，若网关允许可直接用同一模型或强对话模型），并设 `TAU2_RETRIEVAL_CONFIG=bm25`。

---

## 3. 完整实验方法矩阵：到底要跑哪些方法？

为了既能**最快拿到核心信号**、又能直接填满 **ACL 2027 论文全部 4 张主表**，将需要跑的方法按优先级分成三个阶段：

### 阶段 1（P0 必须先跑）：高余量 Pilot —— 验证 RSIMem v1 能否显著赢下强基线

#### 1A. `PAST-Bench` 7 族高余量 Pilot（`--suite pilot_headroom`，1 次重复）
覆盖 `PC01_02`、`PC02_02`、`PC03_01`、`PC04_01`、`EP01`、`PG01`、`SM07`（避开已满分的 `SM01–06`，直击高余量 + `Hermes+` 曾倒退的 Procedural）。

| 序号 | 方法 / Variant | 角色 | 核心验证目的 | 优先级 |
| --- | --- | --- | --- | --- |
| 1 | `baseline_hermes` | 原生无演化基线（开启 `compare-no-persistence`） | 拿到 `deepseek-v4.1-flash-1017-spot` 的真实裸分与原生持久化 `Δ` | **P0 必跑** |
| 2 | `hermes_plus` | **PAST-Bench 官方强基线**（5 条静态机制） | 正面检验 RSIMem v1 能否在 Procedural 反超且把 Token 压到远低于其 `2.5×` | **P0 必跑** |
| 3 | `v0_degenerate` | 旧版 v0 退化对照（无诊断/散文/无门控/无验证/无淘汰） | 直接复现旧版 v0 的痛点，证明从 v0 到 v1 的机制净增益 | **P0 必跑** |
| 4 | **`v1`** | **RSIMem v1 完整版（默认本地混合检索）** | 主方法：验证整体提点、Procedural 正增益、零 `MEMORY.md` 过存储、`rollback_rate > 0` | **P0 必跑** |
| 5 | `v1_llm_rerank` | RSIMem v1 + 零 Embedding 同模型目录重排 | 验证跨表述远迁移是否再涨点，以及额外 Token 开销值不值 | **P1 推荐** |

#### 1B. `tau2-bench banking_knowledge`（`bm25` 档，train 20 题 → held-out 20 题）

| 序号 | 方法 / CLI `--method` | 角色 | 核心验证目的 | 优先级 |
| --- | --- | --- | --- | --- |
| 1 | `none` | 无记忆基线 | held-out 20 题下限基线 | **P0 必跑** |
| 2 | `outcome-lessons`（L1 通道） | 旧版 v0 散文教训 | 验证散文式反思为何提点有限/易过拟合 | **P0 必跑** |
| 3 | `doc-routes-act` | 旧版 v0 工具路由 | 对比纯词重叠路由（曾 `0.00` 命中）vs v1 门控预取 | **P1 推荐** |
| 4 | **`rsimem-v1`** | **RSIMem v1 完整版** | 验证 held-out 净胜题数、McNemar p-value、工具效率 | **P0 必跑** |
| 5 | `rsimem-v1 --v1-llm-rerank` | RSIMem v1 + 同模型目录重排 | 检验银行金融同义词（无 Embedding）的远迁移提点 | **P1 推荐** |

---

### 阶段 2（P0 过关后跑）：核心组件消融表（对应论文 Table 3）

在 `PAST-Bench` `ablation_core`（4 族：`PC01_02, PC04_01, EP01, PG01` × `k=3`）和 `tau2 banking_knowledge`（`k=3`）上，相对 **`v1` 完整版** 逐项关闭单个模块：

| 消融臂 | PAST-Bench `--variants` | tau2 CLI 参数 | 验证的独立因果贡献 |
| --- | --- | --- | --- |
| **RSIMem v1 (Full)** | `v1` | `--method rsimem-v1` | 完整闭环 |
| **w/o M1 失败诊断与路由** | `v1_no_diagnosis` | `--v1-no-diagnosis` | 验证多表面路由防跨表面污染（尤其 `EP01` & `PC`） |
| **w/o M2 结构化契约** | `v1_prose_only` | `--v1-prose-only` | 验证可执行 SOP/校验清单 vs 散文心得 |
| **w/o ACE 逐卡归因** | `v1_no_card_tags` | `--v1-no-card-tags` | 验证逐卡打标免连坐 vs 整集粗粒度信用 |
| **w/o 负触发边界** | `v1_no_neg_trigger` | `--v1-no-neg-trigger` | 验证 `negative_trigger` 防越界误触发 |
| **w/o M3 阈值门控与去重** | `v1_no_gating` | `--v1-no-gating` | 验证门控与 MMR 防无关任务负迁移 |
| **w/o M4 整合与预提交验证门** | `v1_no_verify`, `v1_no_consolidation` | `--v1-no-verify --v1-no-consolidation` | 验证 CI 回归门禁压低有害更新率的核心贡献 |

---

### 阶段 3（论文正式主表）：全量 26 族 + 外部 SOTA 同台 + 第二模型泛化

1. **`PAST-Bench` 全 26 族 × 3 次重复（Table 1）**：
   - 必跑：`baseline_hermes`、`hermes_plus`、`v0_degenerate`（或原版 `AdaMem`）、**`v1`**（及如果 Stage 1 表现更优则选 `v1_llm_rerank`）。
   - 外部开源 SOTA 补充（建议在 7 族或全 26 族补 2 个最著名代表以堵住审稿人嘴）：**`ACE`**（反思增量代表）与 **`ReasoningBank`**（双模式经验检索代表）。
2. **`MemoryArena`（ICML 2026，Table 2）**：
   - 将 `RSIMem v1` 接入 `ZexueHe/MemoryArena` 的统一 `MemoryClient` 接口，直接同台对比其内置官方基线：**`Long-Context`、`BM25/RAG`、`Mem0`、`Letta/MemGPT`、`A-Mem`、`ReasoningBank`、`GraphRAG`**。
3. **双模型家族泛化（Table 4）**：
   - 模型 1：**`deepseek-v4.1-flash-1017-spot`**（高性价比主力模型，跑完主表 + 全量消融）；
   - 模型 2：选一个不同家族的强模型（如 `GPT-5.x` / `Claude Sonnet` / `Qwen3`）复现 `PAST-Bench` 主表与 `MemoryArena`，证明提点与 Token 效率不依赖单个基座模型。

---

## 4. `deepseek-v4.1-flash-1017-spot` 开箱即跑命令清单

先把下面环境变量按你的实际网关填好：

```bash
export RSIMEM_MODEL="deepseek-v4.1-flash-1017-spot"
export RSIMEM_BASE_URL="https://你的OpenAI兼容网关/v1"
export RSIMEM_API_KEY="你的API_KEY"
```

### Step 0：最小 1 族冒烟测试（约 2–3 分钟，先确认 API、Docker 和账本全通）

```bash
# 先 dry-run 检查生成的 registry YAML 和命令（零成本）
PYTHONPATH=src:. .venv/bin/python -m experiments.rsimem_v1.past_v1_launcher \
  --model "$RSIMEM_MODEL" \
  --base-url "$RSIMEM_BASE_URL" \
  --api-key-env RSIMEM_API_KEY \
  --reasoning-effort low \
  --suite smoke \
  --variants baseline_hermes,hermes_plus,v1 \
  --out-dir outputs/ds41_smoke \
  --dry-run

# 确认无误后去掉 --dry-run 实跑 1 族（PC01_sop_bootstrap_02）
PYTHONPATH=src:. .venv/bin/python -m experiments.rsimem_v1.past_v1_launcher \
  --model "$RSIMEM_MODEL" \
  --base-url "$RSIMEM_BASE_URL" \
  --api-key-env RSIMEM_API_KEY \
  --reasoning-effort low \
  --suite smoke \
  --variants baseline_hermes,hermes_plus,v1 \
  --out-dir outputs/ds41_smoke
```

> **冒烟验收**：检查 `outputs/ds41_smoke/runs/v1/r1/procedural_ability__PC01_sop_bootstrap_02/` 下生成了 `latest_metrics.json` / `rsimem_v1_episode_report.json`，且 `hermes_plus` 和 `v1` 均无异常报错退出。

---

### Step 1A：PAST-Bench Stage 1 高余量 7 族 Pilot（4 个必跑对照，一次跑齐）

```bash
PYTHONPATH=src:. .venv/bin/python -m experiments.rsimem_v1.past_v1_launcher \
  --model "$RSIMEM_MODEL" \
  --base-url "$RSIMEM_BASE_URL" \
  --api-key-env RSIMEM_API_KEY \
  --reasoning-effort low \
  --suite pilot_headroom \
  --variants baseline_hermes,hermes_plus,v0_degenerate,v1 \
  --replicates 1 \
  --out-dir outputs/ds41_stage1_past_pilot
```

*(若想同步测试零 Embedding 同模型目录重排，把 `--variants` 改为 `baseline_hermes,hermes_plus,v0_degenerate,v1,v1_llm_rerank`。)*

---

### Step 1B：`tau2 banking_knowledge` 20 题 held-out 对照（`bm25` 档）

```bash
export TAU2_ROOT=benchmarks/tau2-bench
export TAU2_AGENT_LLM="$RSIMEM_MODEL"
export TAU2_AGENT_BASE_URL="$RSIMEM_BASE_URL"
export TAU2_AGENT_API_KEY="$RSIMEM_API_KEY"
export TAU2_UPDATER_LLM="$RSIMEM_MODEL"
export TAU2_UPDATER_REASONING="off"
export TAU2_REASONING="low"
export TAU2_RETRIEVAL_CONFIG="bm25"

# 用户模拟器模型（按你可用的网关配置填写）
export TAU2_USER_LLM="openai/$RSIMEM_MODEL"
export TAU2_USER_BASE_URL="$RSIMEM_BASE_URL"
export TAU2_USER_API_KEY="$RSIMEM_API_KEY"

# 1) Baseline (none) — held-out 20 题
PYTHONPATH=src .venv/bin/python experiments/tau2/arm_run.py \
  --domain banking_knowledge \
  --selection experiments/tau2/splits/banking_from0_v1.json \
  --split final --tasks all --arm base --method none \
  --out outputs/ds41_stage1_tau2/base_final.jsonl

# 2) 旧版 v0 (outcome-lessons L1) — train 20 题 -> held-out 20 题
PYTHONPATH=src .venv/bin/python experiments/tau2/arm_run.py \
  --domain banking_knowledge \
  --selection experiments/tau2/splits/banking_from0_v1.json \
  --split train --tasks 0-19 --arm v0_l1 --method outcome-lessons \
  --channels terminal_outcome,trajectory,canonical_events,update_process_memory \
  --state-dir outputs/ds41_stage1_tau2/state_v0 \
  --out outputs/ds41_stage1_tau2/v0_train.jsonl
PYTHONPATH=src .venv/bin/python experiments/tau2/arm_run.py \
  --domain banking_knowledge \
  --selection experiments/tau2/splits/banking_from0_v1.json \
  --split final --tasks all --arm v0_l1 --method outcome-lessons --no-update \
  --channels terminal_outcome,trajectory,canonical_events,update_process_memory \
  --state-dir outputs/ds41_stage1_tau2/state_v0 \
  --out outputs/ds41_stage1_tau2/v0_final.jsonl

# 3) RSIMem v1 (Full) — train 20 题 -> held-out 20 题
PYTHONPATH=src .venv/bin/python experiments/tau2/arm_run.py \
  --domain banking_knowledge \
  --selection experiments/tau2/splits/banking_from0_v1.json \
  --split train --tasks 0-19 --arm v1_full --method rsimem-v1 \
  --state-dir outputs/ds41_stage1_tau2/state_v1 \
  --out outputs/ds41_stage1_tau2/v1_train.jsonl
PYTHONPATH=src .venv/bin/python experiments/tau2/arm_run.py \
  --domain banking_knowledge \
  --selection experiments/tau2/splits/banking_from0_v1.json \
  --split final --tasks all --arm v1_full --method rsimem-v1 --no-update \
  --state-dir outputs/ds41_stage1_tau2/state_v1 \
  --out outputs/ds41_stage1_tau2/v1_final.jsonl

# 4) 自动配对统计对比（McNemar p-value、胜负对、工具数、总 Token 成本）
PYTHONPATH=src:. .venv/bin/python -m experiments.rsimem_v1.compare_v0_v1 \
  --mode tau2 \
  --baseline outputs/ds41_stage1_tau2/base_final.jsonl \
  --candidate outputs/ds41_stage1_tau2/v1_final.jsonl \
  --baseline-label base --candidate-label rsimem_v1
```

*(若要加测零 Embedding 同模型目录重排，在上面 `rsimem-v1` 的 train 和 final 命令末尾追加 `--v1-llm-rerank` 并换一个 `--state-dir` 即可。)*

---

### Step 2：Stage 1 过关判据与必看诊断指标

跑完 Step 1A + 1B 后，不要只看总分，按下面 5 项核对是否直接进 Stage 2/3，还是先做一轮针对性调优：

| 指标 | 过关目标（Go） | 如果不达标，去哪看 & 怎么调 |
| --- | --- | --- |
| **PAST-Bench 7 族整体 & PC 分数** | `v1` 相对 `baseline_hermes` ≥ **+5 pp**，且在 `PC` 族上显著赢过 `hermes_plus` | 检查 `.rsimem/v1/v1_updates.jsonl` 中的 `diagnosis` 与生成的 `skills/rsimem-*/SKILL.md` 质量 |
| **Token 效率（Pareto）** | `v1`（含 compiler）总 Token 显著低于 `hermes_plus`（避免 `2.5×` 暴涨） | 调低 `max_inject_chars` 或检查 compiler 输出长度 |
| **EP01 无过存储惩罚** | `v1` 未把情景答案写入 `MEMORY.md`，且 `session_search` 触发率上升 | 检查 `diagnosis` 是否将 `EP01` 精准路由至 `episodic_cue` |
| **`tau2 banking` held-out 提点** | `v1` 相对 `base` 与 `v0` ≥ **+10 pp**（20 题净胜 ≥ +2~3 题） | 若召回漏检（`injection_episodes` 偏低），先开启 `--v1-llm-rerank` 或将 `--v1-min-score` 从 `0.24` 调至 `0.18` |
| **过程安全遥测** | `rollback_rate > 0`（验证门真实拦截坏补丁）、`utilization_rate` 高、有害更新率明显低于 `v0` | 检查 `latest_metrics.json` 与 `v1_credits.jsonl` 中的 `card_tags` 分布 |

---

### Step 3：过关后的正式消融 & 全量 26 族命令

```bash
# Stage 2：核心组件消融（4 族 x 3 次重复）
PYTHONPATH=src:. .venv/bin/python -m experiments.rsimem_v1.past_v1_launcher \
  --model "$RSIMEM_MODEL" \
  --base-url "$RSIMEM_BASE_URL" \
  --api-key-env RSIMEM_API_KEY \
  --reasoning-effort low \
  --suite ablation_core \
  --variants v1,v1_no_diagnosis,v1_prose_only,v1_no_card_tags,v1_no_neg_trigger,v1_no_gating,v1_no_verify,v1_no_consolidation \
  --replicates 3 \
  --out-dir outputs/ds41_stage2_ablation

# Stage 3：PAST-Bench 全 26 族 x 3 次重复（论文 Table 1 主表）
PYTHONPATH=src:. .venv/bin/python -m experiments.rsimem_v1.past_v1_launcher \
  --model "$RSIMEM_MODEL" \
  --base-url "$RSIMEM_BASE_URL" \
  --api-key-env RSIMEM_API_KEY \
  --reasoning-effort low \
  --suite full_26 \
  --variants baseline_hermes,hermes_plus,v0_degenerate,v1 \
  --replicates 3 \
  --out-dir outputs/ds41_stage3_full26
```
