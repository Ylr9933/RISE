> 历史文档，保留整理前的研究记录。文中的状态、代码路径和结果应按当时版本理解。
> 完整上下文与原始相对链接见 [整理前的版本](https://github.com/Ylr9933/RISE/blob/71310c4e68c65a21904f631b1fc31909967d03ac/docs/agent_coordination.md)。

# Agent Coordination

Status: `current; shared handshake between the two agents working in this repo`
Date: `2026-09-15`
Owner of this file: the user. Both agents may append to the log.

本仓库目前有**两个 Agent 并行工作**：一个在推进主线实验（L3：HermesNative +
AdaMem），另一个在做代码理解与重构/冗余审计。这份文档是双方的**交接约定**，
目的是避免互相覆盖、删除对方正在使用或正在跑的代码。

> 本文件中的仓库状态（HEAD、工作区改动、热度、测试数）都是**带时间戳的快照**。
> **`git log` / `git status` / 实测测试结果才是权威来源**；引用前请重新核对，
> 并把新观测追加到第 8 节 Log。

## 0. 派单（审计方 → 主线，**v4**，2026-09-16 深夜）

> **v4 相对 v3 的差异**：审计方已把 `memory_systems` 全部重构完（去 mem0 语义 + 去掉
> 按 memory kind 的目录组织），并把 campaign 模型切到 `gpt-5.6-terra`。原来的 W7 已
> **由审计方做完**（见 §8 Log 与 `a815ea3` / `45cbf48` / `453fe83` / `7d06c53`）。
> 因此主线手上只剩下面 **P1 → P3** 三件；P1 是**前置**，不修它后面全是白跑。

### P1｜**先修 worktree 隔离**（前置，半小时）
- **问题（已实测）**：`RSIMem/.venv` 的三个 editable 安装**指向不一致** ——
  `rsimem`/`past_bench` 指向主工作区 `RSIMem`，但有人把 `hermes_agent` 重装指向了
  worktree `RSIMem-w2-v3`。结果：**从 worktree 跑，`rsimem`/`past_bench` 仍然 import
  主工作区** ⇒ 在 worktree 里改 `src/rsimem/**` **静默不生效**，测出来的是主工作区的代码。
- **修法（零安装，已实测可行）**：worktree 里一律加 `PYTHONPATH` 前缀——
  `PYTHONPATH=<wt>/src:<wt>/benchmarks/past-bench/src:<wt>/benchmarks/past-bench/agents/hermes-agent`
  （实测三者全部解析到 `<wt>`；`PathFinder` 排在 `_EditableFinder` 之前所以覆盖生效）。
  或者建独立 venv（`RSIMem-w2-v3/.venv` 现为空目录）。
- **⚠️ 同时**：`tests/core/test_baseline.py::test_matching_baseline_identity_passes`
  目前红的唯一原因就是这个混装。修好后它应该变绿。

### P2｜**W7c：让通道子集真正能启动 + 进 provenance**（主线，W9 的前置）
- **为什么**：W7 已在**库层**做完（`FeedbackView` 可表达任意子集、AdaMem 侧只产出被请求的通道），
  但**没有任何启动路径能把子集带进一次真实 run**，而且**子集没进 provenance**——
  run 里只会记 `feedback_view: "custom"`，**看不出这一臂给了哪些通道**，W9 的
  add-one/leave-one-out 表就无法从 artifact 反查。
- **做什么（一次做完，半做会产出不可诊断的 provenance）**：
  1. `admem_launcher.py` 加 `--feedback-channels <csv>`（**默认空 = 现行为**）⇒ 既有
     `request_digest` 与 materialization **必须逐字节不变**；
  2. 通道集合写进 `AdaMemUpdateResult` / `AdaMemPolicyReceipt` / `run_manifest.json` /
     `feedback_request.json`（`AdaMemUpdateResult` 在 `memory_systems/adamem/adapter.py`）；
  3. `admem_validation_audit.py` 的 `feedback_view == "trajectory_only"` 硬断言改为
     **按声明的通道集合校验**，否则新臂会被审计拒绝；
  4. 矩阵驱动脚本（add-one：从空集逐个加；leave-one-out：从满配逐个减）。
- **验收**：默认路径 byte-identical；任一子集可在 artifact 里反查；缺料 fail-closed。
- **注意**：`memory_systems/**` 现在归审计方在改（Phase D/E），**动前先看 §8 Log 最新时间戳**。

### P3｜**W5：修循环的 revision 校验**
- **问题**：`formal_manifest.code_revision` → `run_replicate_batch(code_revision=…)` →
  `run_manifest.json`；聚合只把 `run_manifest["code_revision"]` 与
  `formal_manifest["code_revision"]` 比 —— **拿 manifest 与它自己传下去的值比，从不与实时
  git 比**。后果：**dirty tree 与跑动中改代码都检测不到**。W7c 与 W5 都改 `experiments/adamem/*`，
  可以一起做。
- **修法（不破坏冻结 artifact）**：**新增** `observed_code_revision`，在 batch 启动时**实时读 git**
  写入，聚合校验它；`code_revision` 保留为「声明值」；不一致即判 provenance 失败。
- **验收**：新增一个测试：声明值一致但实时 git 不同 ⇒ 聚合 fail-closed。

### ⚠️ v4 的两条强制知会（会直接影响你手上的 run）
1. **campaign 模型已改为 `gpt-5.6-terra`**（`7d06c53`）。所有 frozen-model 默认值都改了，
   `FROZEN_MODEL_ID` 现在是 terra ⇒ **旧 manifest 会被 base-memory / all-memory-off 的
   frozen-model 断言拒绝**，这是有意的 fail-closed（不同模型=不同配置，不得混算）。
2. **网关 override 已泛化**：`run_agent.py` 里那个 `reasoning_effort: "none"` 原来**只对
   `gpt-5.6-luna` 按模型名生效**，而它其实是**网关路由**的属性（该路由拒绝"带工具的
   no-reasoning 请求"）⇒ 任何别的模型走同一路由都会被拒。这很可能就是之前换模型 API 一直
   失败的原因。现已改为集合判断 `_NO_REASONING_GATEWAY_MODELS`，luna 行为不变，terra 已覆盖。
   已按规矩披露于 `benchmarks/past-bench/RSIMEM_MODIFICATIONS.md`。

### 审计方（我）现在在做，**请勿并发改动**
`memory_systems/**`、`memory/ingestion.py`、`memory/component_policy.py`、
`docs/architecture.md`：Phase D（删兼容别名）、Phase E（文档纠偏）、
`FEEDBACK_CHANNELS` 层间清理、W11a/W11c 四组分类退役。

---

## 0. 附：v3 原文（结构说明仍然有效）

**⚠️ 结构变了：从「对齐基准」变成「信息必要性」。**
论文故事见 `docs/story_and_code_realignment.md`（v2）：
> **从信息论的角度：一个记忆系统要能递归地自我改进，至少需要看到什么信息？**

**设计原语 = 通道清单 + 任意子集**（不是嵌套阶梯）；消融方式 = **add-one + leave-one-out**。

| 阶段 | 内容 | 谁 | 状态 |
| --- | --- | --- | --- |
| **1** | 主结果（AdaMem 在基准原生评估下） | 主线 | W0 ✅ / W1 进行中 / W2–W4 待做 |
| **2** | **把通道变成可控的**（阶段 3 的前置） | **审计方** | W7 / W8 待做 |
| **3** | **必要性实验（论文核心）** | 主线（需 provider） | W9 待做 |
| **4** | L 轴（独立轨） | 审计方 | W10 待做 |
| **5** | 清理（低优先） | 主线 | W5 待做 |
| — | ~~轮次循环~~ | — | **W6 已被 W10 取代** |

**一、执行顺序（按优先级，不是按编号）**：
```
W0 → W1 → W2 → W3 → W4      ← 阶段 1，主线正在做
W7 → W8                      ← 阶段 2，审计方，与阶段 1 并行
W9                           ← 阶段 3（核心，需 W7）
W10                          ← 阶段 4，独立轨
W5                           ← 阶段 5，低优先
W6                           ← 已取代，仅作 D2 失败时的回退
```

**二、W0–W4 的编号与内容不变**（主线正在做，不要重排）。
**三、W7–W10 的编号保留（虽在文档里排在 W5/W6 之前），因为 §8 Log 已按这些编号记录过。**

**背景变更（必须读）**：审计方完成 PAST-Bench 原生协议审计，发现**我们此前的主实验协议
与基准有根本性偏离**，三个环节全断：

1. 我们的 launcher 硬编码 `--persistence-variant with_persistence`（`admem_launcher.py:195`），
   与 `--compare-no-persistence` **硬冲突** → `cli.py:2209-2214` 直接 `SystemExit`。
2. 因此我们的 run **没有 `sequence_comparison.json`**（实测：只有
   `sequence_results.json` + `sequence_summary.json`）。
3. `past-bench v2-report` **要求** `sequence_comparison.json`，否则
   `cli.py:3517-3519` `raise SystemExit(f"missing {comparison}")`。

**⇒ 我们主表上每个数字都是自己的度量，不是基准的。基准头号指标
`FamilyEvolveScore = max(0,ablation_lift) × …` 在我们的设计上是 `None`**
（`ablation_lift` 需要 `without_persistence` 变体）。

---

### W0｜提交当前工作区（W1 的前置）
- **做什么**：提交工作区（26 个未提交改动：审计方的 L3 CLI / 分析工具 / `campaign` 模块 + 测试）。
- **验收**：全量 `pytest` **910 passed**；`compileall` 通过；`git diff --check` 干净；
  提交后 `git status --porcelain=v1` 为空。
- **注意**：`.gitignore` 已忽略 `outputs/`、`.scratch/`、`.tmp_pytest/`。

### W1｜把协议改成基准的配对协议
- **参考**：`benchmarks/past-bench/README.md`（`--compare-no-persistence`）、
  `cli.py:2243-2249`（变体构造）、`cli.py:3504-3529`（`v2-report`）。
- **W1a（主线）**：launcher 去掉硬编码的 `--persistence-variant with_persistence`
  （`experiments/adamem/adamem_launcher.py:195`），改用 `--compare-no-persistence`。
- **✅ W1b（审计方已完成，2026-09-16）**：配对变体与 AdaMem 策略的冲突**已修**。
  - **实证过的冲突**：`build_hermes_extra_body(persistence_enabled=False, policy=…)`
    → `ValueError: Hermes-native AdaMem policy requires native semantic memory`
    （`runner/self_evolve.py:172-184`）。两个变体共享一个 `sequence` 对象
    （`cli.py:2111` 设置该字段）→ `without_persistence` 变体必然崩。
  - **修法**（已应用，`benchmarks/past-bench/src/past_bench/cli.py` 变体循环顶部）：
    循环前保存原值，每轮按 `persistence_enabled` 决定是否带上策略——
    **不削弱校验**，只决定哪个变体携带策略。
  - **已文档化**：`benchmarks/past-bench/RSIMEM_MODIFICATIONS.md`
  - **回归测试**：`tests/hosts/test_paired_protocol_policy_scoping.py`（3 个）
- **⚠️ W1c（主线必须做，在正式跑之前）**：**单族配对 smoke run**（约 5–10 分钟）。
  这是唯一能证明整条配对链路真的通的办法——我们此前从没跑过配对。判据：
  - [ ] 产出 `<trace_dir>/with_persistence/` 与 `without_persistence/` 两个目录
  - [ ] 产出 **`sequence_comparison.json`**（含 with / without / delta）
  - [ ] 不出现 `conflicts with an unpaired --persistence-variant`
  - [ ] 不出现 `requires native semantic memory`
- **验收**：
  - [ ] 单族配对产出 `sequence_comparison.json`
  - [ ] `past-bench v2-report <trace_dir>` 成功

### W2｜跑配对主实验（provider，成本 **×2**）
- **做什么**：26 family × 3 replicate × {B0 静态, B2 AdaMem} × {persistence on, off}。
- **估计**：历史同类单遍 4.3h → 配对后约 **17–20 小时**。可断点续跑。
- **验收**：
  - [ ] 每族都有 `sequence_comparison.json`
  - [ ] `past-bench v2-report <trace_dir>` 成功，产出 `v2_task/family/ability/benchmark_report.json`
  - [ ] 报告里 `FamilyEvolveScore` **不是 `None`**

### W3｜`--reflection-off` 消融（**零成本，基准自带的通道对照**）
- **参考**：`cli.py:3703` help 原文 *"§15 reflection_off control: disable Hermes reflection on
  this run"*；生效点 `cli.py:2278-2279`；episodes 路径在 `cli.py:3231`。
- **为什么做**：它精确关掉"每轮反思并把教训持久化进同一个记忆库"这个机制——
  **基准亲手提供了"反馈通道"的对照**，正好是我们卖点 A（反馈通道是一阶变量）。
- **注意**：它**不会**移除 manifest 里声明为 `bucket: reflection` 的真任务，也不改评分。
- **验收**：同一族跑 reflection on/off 两组，比较 `AblationLift`。

### W4｜报告层对齐基准
- **做什么**：
  - [ ] 主表改读 `v2_ability_report.json`（**唯一正确的 per-ability 来源**，
        按 `primary_ability` 分组，`metrics/v2_layer1.py:295-320`）
  - [ ] 列名从 Semantic/Episodic/Procedural/Proactive 改为基准的四个 ability：
        `memory_ability` / `procedural_ability` / `proactive_information_gathering` / `update_ability`
  - [ ] 把我们旧的四个组名**标注为历史遗留**（出处：
        `experiments/base_memory/all_memory_off_formal_aggregate.py:21-26`）
- **⚠️ 必须显式说明的两个基准怪癖**：
  1. **PG01–06 被静默排除**在头号指标之外（这 6 族没有 baseline bucket，
     `runner/self_evolve.py:2491-2499`）→ 基准头号数只覆盖 **20/26 族**。
  2. **shipped config 与 `family.yaml` 不一致**：重新生成得 215 episode（control 82），
     shipped 是 204（control 71）。引用时以 shipped 为准并注明。

### W7｜**通道集合泛化**（审计方做；阶段 3 的硬前置）
- **为什么**：现在 `_FEEDBACK_ALLOWLIST` 是 **6 个固定命名集**（F0–F5，且嵌套）。
  而设计原语是**任意子集**（用户 2026-09-16：*"并行选，而不是一定要阶梯状"*）。
  **没有这个改动，add-one / leave-one-out 的实验矩阵根本摆不出来。**
- **涉及文件**：`src/rsimem/benchmarks/past/adapter_contracts.py`（`_FEEDBACK_ALLOWLIST`、`FeedbackView`）；
  `src/rsimem/memory_systems/semantic/mem0_flat/adamem_adapter.py`（`build_feedback_request` 的 allowlist）
- **做什么**：`FeedbackView` 接受**显式的通道子集**；`F0–F5` 降为**命名便利**（保留兼容）。
  同步：`experiments/adamem/adamem_runtime.py` 的 builder 按子集产出通道。
- **验收**：
  - [ ] 任意子集可通过构造（如 `{terminal_outcome, provenance_joins}`，**跳过 trajectory**）
  - [ ] `F0–F5` 仍可用（向后兼容）
  - [ ] 缺料时 `audit_information_closure` **fail-closed**

### W8｜**插桩对照**：`native` vs `native+ledger`（审计方做；**所有主张的前提**）
- **为什么**：我们一切"观测不扰动"的主张都建立在插桩是**纯观测**上。
  `rsimem_mode` 三取值：`native` / `native+ledger` / `native+adapter+ledger`；
  `native` 时桥**不激活**（`hermes.py:1085`）。
- **做什么**：同一个族，分别用 `native` 与 `native+ledger` 跑（配对其他设置固定，**单变体即可**）。
- **判据**：**分数必须相同**。
  - 相同 → ✅ 插桩是纯观测，前提成立
  - 不同 → ⚠️ **严重**：插桩扰动行为，我们所有"观测"主张都要重审
- **成本**：2 个族级 run（便宜）

### W9｜**必要性矩阵**：add-one / leave-one-out（主线做，需 provider）★**论文核心**
- **参考**：`docs/story_and_code_realignment.md` §2/§4
- **为什么是基准惯例而非自造**：PAST-Bench 自带两个脚本——
  `run_hermes_plus_mechanisms_full.sh`（**add-one**，"single-mechanism additions"）与
  `run_hermes_plus_procedural_full_minus_one.sh`（**leave-one-out**，"full minus one"）。
- **做什么**：
  - **add-one**：从空集合出发，每次只加一条通道
  - **leave-one-out**：从满配出发，每次只去掉一条通道
- **四条结论（2×2）**：必要且不可替代 / 可替代 / **协同** / **冗余**
- **前置**：**W7 必须先做完**
- **验收**：
  - [ ] 每条通道都有 add-one 与 leave-one-out 两个数
  - [ ] **MemQ 去掉 `provenance_joins` 应崩**（缺则 `compute_bellman_td_and_accumulate` 静默产零边）
  - [ ] **Recuris 去掉 `update_process_memory` 应崩**（L0 = 算子失忆）
  - [ ] AdaMem 的结果是**发现**，不预设

### W10｜**L 轴：D2（τ²-Bench）**（审计方做；独立轨，可与阶段 1 并行）
- **为什么**：L 轴（"算子是否看得到自己的更新历史"）是**递归的判据**，
  而 PAST-Bench **没有多轮协议**（`teach_rounds` 只在 `single_task` 模式，且该模式无法配对；
  **26 族全是 `episodes` 模式**，`test: 0`）。τ²-Bench 是唯一有真多轮的数据集。
- **三步（每步有判据）**：
  1. **可行性**（半天，**零 LLM**）：`setup.sh` 拉 tau2-Bench + 打 patch + 装 +
     `recuris check-data` + 用 `ScriptedLLM` 跑通最小 smoke → 判据：出 `sequence_results.json`
  2. **连通**：配我们的 API，跑 1 个族 × 少量 sim → 判据：分数合理
  3. **L0 vs L1 消融**（若 1–2 通过）：Recuris 每轮注入 `review + lessons + ledger tail +
     changelog + regression suspects`；**关掉 = L0，打开 = L1**
- **⚠️ 三条风险**：①需拉 tau2 + 901 行 patch；②`max_sims: 1400` × 4 轮，LLM 成本不小（可调）；
  ③别人的 30k 行代码
- **不阻塞阶段 1–3**（独立轨）

### W5（可选）｜两件清理
- [ ] **`memory_systems` 退役**：保留 `mem0_flat/adamem_adapter.py`（AdaMem 策略本体，
  被 `hermes_adamem_policy.py` 与全部 `experiments/adamem/*` 依赖），
  把它搬到 `semantic/adamem/`；退役 `mem0_flat/{policy,prompts,prompt_adapter,utility_gate}.py`
  （连带动 `src/rsimem/memory/*` 6 个文件 + `hosts/hermes/hermes_past_bridge.py`）。
  详见 `docs/mem0_retirement_plan.md` 阶段 2。
- [ ] **修 provenance 缺陷**：revision 校验是循环的（manifest 与它自己传下去的值比，
  从不与实时 git 比）。新增 `observed_code_revision`，聚合校验它。
  详见 `docs/execution_checklist_20260916.md` §A0.1。

### W6｜多轮更新协议（**已被 W10 取代，除非 D2 走不通**）
> **2026-09-16 晚更新**：用户倾向「不在 PAST-Bench 上自造轮次循环」（怕自造不靠谱），
> 改为在 **D2（τ²-Bench）** 上用 Recuris 已有的多轮协议测 L 轴 → 见 **W10**。
> **本节保留**，仅当 D2 不可行时回退到这里。
> **⚠️ 硬依赖：W6 必须先有 `CampaignLedger`（= 上面的 B2.1/缺口 D）。**
> 没有它，每轮 update 都是**失忆**的（第二轮只看得到「当前 policy + 本轮 prefix」，
> 看不到上一轮改了什么、为什么改、改完效果如何）⇒ **那只是"重复多次的 self-improve"，
> 不是 RSI**。判据：**更新器的输入里有没有它自己的更新历史**（`round_loop_protocol.md` §9）。
> **顺序**：`CampaignLedger` → W6（L0）→ **W6+L1 消融**（没人做过的那一格）。
- **背景**：用户拍板——**给 outcome**（提到真正的 F2），**且每一轮都要评测**（得到改善曲线）。
- **依据**：Recuris 的诊断器输入含 `matrix`（outcome）+ `trajectories` + `failure_details`
  + `fingerprint`（`Recuris/src/recuris/metaagent/downstream.py:186`）。我们此前只给轨迹、
  不给 outcome，**比领域所有方法都严苛**，无法同边界比较。
- **形态**：
  ```text
  for k in 1..N:
      prefix 在 policy_{k-1} 下跑
      policy_k = update(parent = policy_{k-1}, feedback = prefix 的 F2 视图)
      suffix 在 policy_k 下跑        → s_k
  ```
- **改动**：`admem_launcher.py:271`（`policy_root` 硬编码 → 加 `parent_policy` 参数）、
  `:409`（`update_policy(parent=…)`）、`:423`（`policy_active.json` 已写但无人读 → 下一轮读）、
  外层加循环、反馈加 outcome 字段。**`build_outcome_only_feedback` 已存在可直接复用。**
- **不变式（必须守住）**：更新器**只读 prefix**（`admem_launcher.py:389`）⇒ 评测集永不喂回
  ⇒ 所有轮次共用同一 held-out cohort，**无泄漏**。
- **⚠️ 跑之前必须验证**：每轮 eval 的写入去向（`persistence_allowed` 下会不会污染主状态）。
- **⭐ L 轴（正交于 F 阶梯）**：`L0` 无更新过程记忆（= 重复的 self-improve）；
  `L1` 有历次 `(改动, 结果分, 决策)`（= RSI）。**定义 `RSI ⟺ L≥1`。**
  L 是**层 2 的通道**，不在 F0–F5 内 ⇒ 必须走 `InformationRequirement` 声明，
  否则信息闭合审计 fail-closed。**这是输入侧增加，不违反不变量。**
- **每轮落盘（= layer 2 的 `CampaignLedger`）**：`round_index` / `parent_policy_version` /
  `candidate_policy_version` / `request_digest` / `patch_digest` / `feedback_view` /
  **`round_score`** / `outcome` / `cost`。**这就是用户说的"layer 2 因此变得承重"。**
- **成本**：迭代曲线 N× （N=3 → 3×）；**该臂不需要配对**（配对只给主表的 `AblationLift`）。
- **⚠️ 定位必须一起收窄**：Recuris 的 `gates.py` **已实现我们为 layer 2 设计的全部四个契约**
  （`held_out_paired_gate` / `leakage_check` / `fingerprint_verify` / `Ledger`），
  其 docstring 自述这是 *"the load-bearing part"*。⇒ 改说"我们做成**方法无关**且
  **与基准指标可对齐**的版本"，**不说"我们提出验收门/ledger"**。

### ⛔ 明确不做
`MemEvolve` 接入（暂缓）· `MemPro` / `ALMA` / `MemCoE` / `Janus`（更新器不在仓库 / 无标识符）·
纯记忆方法作为新实验臂 · 删除 `mem0_flat` 整个目录（承重）· **多轮迭代测量**
（基准的 `teach_rounds` 只在 `single_task` 模式，而 26 族全是 episodes 模式；
且 `single_task` 不建 persistence backend，无法做配对 —— **基准没有为 26 族提供多轮测量**）

### ⚠️ 不可违反（`implementation_handoff_checklist.md` §3.1.1）
输入侧收窄不干预输出决策（**新增 component hook 不违规**）· 两代 artifact 不得混算 ·
不得改变主实验输入的 `request_digest`

---

## 1. 基本约定

1. **改文件前先看时间戳。** 如果目标文件在最近几小时内被改动过，先在本文件
   Log 里登记一行说明你要改什么，再动手。
2. **不要删除已跟踪（tracked）文件**，除非在 Log 里登记并说明理由。未跟踪的
   构建产物（`__pycache__/`、`build/`）可以清。
3. **不要动对方声明的工作区。** 见第 2 节的 do-not-touch 清单。
4. **任何改动后跑一次基线**（见第 3 节）。若测试数变化，在 Log 里写明原因。
5. **正式实验的冻结 artifact 不可改写**：`outputs/` 下的既有结果只读；失败
   attempt 保留为 provenance，不清理。

## 2. Do-Not-Touch（区域约定 + 热度快照）

以下文件/目录属于主线实验 Agent 的活动区，审计方**不改、不删**：

```text
experiments/adamem/*
experiments/base_memory/*
experiments/replicate_batch.py  experiments/replicate_batch_audit.py
src/rsimem/hosts/hermes/*
src/rsimem/memory/live_writeback.py
src/rsimem/memory/component_*.py
src/rsimem/memory_systems/semantic/hermes_adamem_policy.py
src/rsimem/experiment_manifest.py
```

实测热度（**快照，2026-09-15 13:30；用前请重新 `git status` 核对**）：

| 文件 | 最后修改 | 备注 |
| --- | --- | --- |
| `experiments/adamem/hermes_native_formal_launcher.py` | 2026-09-15 13:28 | 已随 `f3e2306` 提交（"fix formal suite failure progress"） |
| `tests/experiments/adamem/test_hermes_native_formal_audit.py` | 2026-09-15 13:28 | 同上 |
| `experiments/adamem/adamem_validation_aggregate.py` | 2026-09-15 11:36 | 已提交 |
| `experiments/adamem/adamem_runtime.py` / `adamem_launcher.py` | 2026-09-15 11:27 | 已提交 |
| `tests/hosts/test_hermes_integration.py` | 2026-09-15 10:54 | 已提交 |
| `src/rsimem/experiment_manifest.py` | 2026-09-15 10:52 | 已提交 |
| `src/rsimem/memory/live_writeback.py` | 2026-09-15 03:51 | 已提交 |

**注意**：上面的"已提交"指的是工作区干净，**不代表该文件不再被改动**——主线
Agent 仍在同一批文件上迭代（见 13:28→13:30 连续两次提交）。改动前务必重新核对
时间戳与 `git log`。

审计方活动区（主线方如需改动，建议同样先登记）：

```text
docs/refactor_audit_20260915.md
docs/agent_coordination.md
```

### 2.1 不可删除的能力清单（dormant，勿按"死代码"清理）

以下模块当前**零引用或仅测试可达**，容易被误判为死代码，但它们是为后续分析
实验或 L4 预留的能力。**清理前必须先在本文件 Log 中登记并获得确认。**

| 模块 | 行数 | 为什么保留 |
| --- | ---: | --- |
| `memory/extraction_prompt_optimizer.py` 及其家族（`pure_extraction_optimizer`、`extraction_optimizer_{builder,corpus,capture,contracts,provider,audit}`、`optimizer_content_boundary`） | 5,129 | 已退役但**完整可用**的"证据门控规则编辑"方法实现；是分析实验"策展反馈 vs 原始轨迹"的现成对照载体。2026-08-28 引入，2026-09-02 由 `e9f1c8f Remove stopped extraction proposal entrypoint` 主动停止，2026-09-15 由 `beb2f6c` 正式由 AdaMem 取代。**用户 2026-09-15 决定暂不清理。** |
| `benchmarks/past/{adapter_contracts,adapter_harness,past_bench_adapter,past_runtime_coordinator}.py` | 743+ | 类型化 host/method adapter 边界；L4 接入第三方 RSI 方法所需的统一接口骨架（当前仅测试可达） |
| `memory/extraction_optimizer_store.py` | 217 | `0700/0600` 权限 + split-gated 读（optimizer 只读 TRAIN、validator 只读 VALIDATION、future-test 需匹配 active artifact），是"可泛化"纪律的实现 |
| `memory/extraction_validation_runtime.py`、`extraction_offline_validation.py`、`extraction_prompt_validation.py`、`extraction_validation_adapter.py`、`extraction_matched_activation.py` | 4,130 | 离线/匹配验证运行时 = 论文所述"验证接口"的实现；⚠️ **2026-09-16 更正（原写『经 bridge `hermes_past_bridge.py:462-575` 不可达』是错的）**：`semantic_writeback_mode="static"` 时该段**可达**，而 `static` 是 `self_evolve.py:150` 允许的唯一非 `disabled` 模式，且 bridge `:411-412` 要求它只能在 `native+ledger` 下运行 ⇒ 这条链正是仪器的写入机制，**不是**死代码 |
| `memory/extraction_projection.py`、`extraction_feedback.py` | 2,868 | family/benchmark 证据平面契约（Opportunity/Use/Outcome）；与 pure_process 平面构成"不同粒度反馈"对照 |
| `memory/pure_extraction.py` | 1,960 | **框架本体**：可归因反馈记录（`derive_from_evidence`）。注意优化器语料类嵌在其中（`:841`、`:1124`），必须保留本体 |
| `memory/policy_feasibility.py`、`policy_feasibility_fixture.py`、`policy_replay.py` | 2,368 | 六层 policy 可行性与确定性重放夹具，对应"整 lifecycle 打 hook"的分析能力 |
| `memory/component_{policy,boundary,observation,audit}.py`、`policy_contracts.py`、`hook_contract.py`、`lifecycle_surfaces.py` | — | 框架主干（六阶段 hook + 六组件）。organization / retrieval / exposure / use 的薄层是**待填的方法槽**，不是冗余 |

**若日后确定要清 `extraction_prompt_optimizer` 家族**：干净切割清单见
`docs/refactor_audit_20260915.md`；注意需外科手术式修剪
`pure_extraction.py:841`、`:1124` 两个语料类，而 `pure_extraction.py` 本体必须保留。

## 3. 基线与验证

**基线** = 动手改代码之前，先记录一份"当前代码是健康的"可复现证据。
它只在被测的那个 revision 上有效；代码一提交变化就要重跑。

```bash
cd <repo>
mkdir -p .tmp_pytest
TMPDIR="$PWD/.tmp_pytest" .venv/bin/python -m pytest -q -p no:cacheprovider
```

实测记录：

| 时间 | revision | 结果 |
| --- | --- | --- |
| 2026-09-15 约 12:00 | `a77d7ff`（工作区含约 291 项未提交改动） | `874 passed in 142.51s` |
| 2026-09-15 约 13:35 | `f3e2306`（工作区干净） | `875 passed in 130.83s` |
| 2026-09-15 约 15:00 | 工作区含「纯 trajectory」输入改动（未提交） | **`878 passed in 134.03s`**（原 875 + 新增 2 个 feedback 边界测试 + 1 个 view 隔离测试） |

数字变化的原因：`beb2f6c` 重排了测试目录（删除 legacy 测试、新增 component
测试），`f3e2306` 新增 36 行 formal-audit 测试，净 +1。

用法：改前记一次 → 做改动 → 改后重跑。仍是同样的 passed 数（或按预期变化）才算
安全；否则先判断是本次改动引入的还是原本就存在的。

- 注意：`TMPDIR` 必须指到工作区内，否则 pytest 会以
  `No usable temporary directory` 直接失败（沙箱限制，不是代码问题）。
- **跑完请删除 `.tmp_pytest/`**（`rm -rf .tmp_pytest`），否则它会以未跟踪目录
  出现在 `git status` 里，可能被 `git add -A` 误提交。

## 4. 共享事实

- 生产主线可达：**162 模块 / 81,603 行**（`rsimem.*` + `experiments.*` +
  vendored `past_bench.*`，含 `benchmarks/past-bench`）。
- **Stage 5 重构已提交**：`beb2f6c`（2026-09-15 12:46，269 文件，
  +66,025/−36,009），随后 `f3e2306`（13:30，formal suite failure progress）、
  `dfe3d14`（docs record formal provider rejection）。工作区干净（除本文件）。
  此前"约 291 项未提交改动"的说法已过时。
- 注意：`docs/refactor_audit_20260915.md` 是在未跟踪状态下被 `beb2f6c`
  一并提交的。它现在是**已跟踪文件**，改动时按第 1 节约定登记。
- 实验分层（用户定义）：**L1** no-memory → **L2** memory system（换某一类
  memory kind 的 backend）→ **L3** memory + RSI 方法（AdaMem 是第一组）→
  **L4** 把 RSIMem 的信息摄入聚焦装配到第三方 RSI 方法上。
- 完整能力台账与缺陷清单见 `docs/refactor_audit_20260915.md`。

## 5. 待主线 Agent 处理（审计方发现，未改动）

### 5.1 缺陷 C1–C7

其中 5 项落在主线 Agent 的热区，审计方**主动让路未修**：

| # | 位置 | 问题 | 冲突 |
| --- | --- | --- | --- |
| C1 | `experiments/adamem/adamem_validation_aggregate.py:160` | `rollback_rate` 恒为 0（无任何代码产出 `reason_code="rollback"`），会被误读成"回滚机制已验证" | 热区 |
| C6 | 同上 `:168-181` | 第一个 harmful-update 循环被 `:182` 的 `harmful = 0` 覆盖，`updated_count` 为死变量；只有 `:183-190` 的 family 级循环有效 | 热区 |
| C7 | `tests/hosts/test_hermes_integration.py:2852, :2890` | `pytest.raises(..., match="retired")` 后提前 `return`，其后约 63 行旧测试体不可达 | 热区 |
| C3 | `src/rsimem/experiment_manifest.py:161` | 使用 `sys.version_info` 但模块未 `import sys`；该函数无调用者（潜在 `NameError`） | 热区 |
| C2 | `src/rsimem/memory/adaptation_contract.py:17` | `require_extraction_prompt_artifact` 零调用 → 两代 adaptation 的隔离目前只是文档约定，运行时未强制 | 调用点应在 `live_writeback.py`（热区） |
| C4 | `src/rsimem/hosts/hermes/hermes_host_adapter.py:80, :761` | `getattr(bridge, "_wrap_skill_handlers")` 死分支；`_PromptMemoryStore.__module__` 被改写为历史身份 | 主线 Agent 区域 |
| C5 | `mem0_flat/{prompts,__init__}.py` | v1 `FACT_EXTRACTION_PROMPT` / `SEMANTIC_RETRIEVAL_SCORER_PROMPT` 生产不可达，仅测试引用 | 无（但建议保留作 MemBase 契约锚点，只加注释） |

审计方建议：**C1/C6 优先**（直接影响结果表"可归因"的可信度），C2 需要产品决策
（让隔离真正生效 vs 删除纸面守卫）。

### 5.2 L3 正式实验启动前的两个门禁问题

审计方用 provider-free 方式复核了
`outputs/hermes_native_adamem_formal_20260915/`，结论：**artifact 全部就绪，
`formal_progress.json` 不存在（即正式套件未启动）**，但有两点需先解决：

1. **manifest 绑定的 revision 已落后两个提交（需重新冻结）**：
   `formal_manifest.json` 绑定
   `code_revision = {git_revision: a77d7ff…, working_tree: stage5-cleanup}`，
   而当前 HEAD 已是 `f3e2306`——`beb2f6c`（Stage 5 重构）与 `f3e2306`
   （formal-launcher 修复）都在其后。工作区现在已干净，**原先的"未提交改动"
   风险已消除**，但冻结 manifest 与实际要跑的代码仍不一致。建议启动前重新生成
   manifest，使其绑定最终 revision。
2. **endpoint 不一致**：manifest 与 `provider_preflight.json` 使用
   `https://kuaipao.ai/v1`，而 `configs/agents.yaml:10` 声明
   `https://coding.tu-zi.com/v1`。README 要求"对确切的 base URL 与 model 做
   探针"，请确认 launcher 实际使用的端点与探针端点一致。

## 6. 待审计方处理

- C2 的产品决策（等用户确认）。
- 框架接线审计：`pure_extraction.py` 的反馈记录"写了没人消费"、family/
  benchmark 平面"只被已休眠的优化器读取"、bridge `:462-575` 的
  validated-extraction 路径"构造即不可达"。
- **【新增】输入粒度阶梯已设计但未接线**：`benchmarks/past/adapter_contracts.py:404-411`
  的 `FeedbackCondition` F0–F5 是一个严格嵌套阶梯（`F0 {}` → `F1 {terminal_outcome}`
  → `F2 +trajectory` → `F3 +canonical_events` → `F4 +provenance_joins`
  → `F5 +counterfactual_replay`），并有 `MethodCapabilities.required_feedback`
  让方法声明可消费档位。但生产侧**零消费者**：`FeedbackCondition` / `FeedbackView`
  只在 `tests/core/test_adapter_contracts.py` 中被构造。live 路径用的是**方法私有**
  的 `AdaMemFeedbackView`（`mem0_flat/adamem_adapter.py:64`，只有一个取值
  `FULL_TRAJECTORY`）。
- **【新增】输入侧组装没有中立层**：`build_pure_process_feedback` 住在
  `experiments/adamem/adamem_runtime.py:182`，即 **AdaMem 实验协议内部**。第二个
  方法要用同一套输入收窄，只能 import 该协议模块（架构错位）或复制（分叉）。
- **【新增】当前 `FULL_TRAJECTORY` 缺 `terminal_outcome` 通道**：
  `adamem_runtime.py:235` 把 `outcome` 硬编码为 `"train_prefix_completed"`，
  真实的 `trace_end.passed` / `failure_modes` 未被读取。按 F 阶梯对照，当前视图
  形状≈F3 但缺 F1 的 outcome 通道。
- `configs/sensitivity/oracle_seed_registry_*.json`（4 个，零引用）的删除，
  等主线 Agent 空闲时再动（已跟踪文件）。

## 7. 决策登记（已定，勿重复讨论）

| 日期 | 决策 | 依据 |
| --- | --- | --- |
| 2026-09-15 | **`extraction_prompt_optimizer.py` 家族暂不清理**，标记为 `dormant — retired method, retained as comparison candidate` | 它是除 AdaMem 外唯一完整的方法实现；虽然与 AdaMem 抢同一个 `semantic × extraction` 槽位、填不了其他 component 的空槽，但它是分析实验"策展反馈 + process-signal gate vs 原始 full trajectory"的现成对照载体。当前主线在途（约 291 项未提交），删 5,129 行风险大于收益 |
| 2026-09-15 | **`memory/` 下不做删除**，只做能力标注 | RSIMem 的定位是整 lifecycle 的证据/归因/验证框架；"当前未被消费"≠"应当删除" |
| 2026-09-15 | C1–C7 缺陷修复**让路**给主线 Agent | 7 项中 5 项的目标文件位于主线热区（详见第 5.1 节） |
| 2026-09-15 | 仅清理**未跟踪/被忽略**的构建残渣；已跟踪文件（如 `configs/sensitivity/*`）等主线空闲再处理 | 避免与在途改动冲突 |
| 2026-09-15 | **RSIMem 只做输入侧收窄，不干预方法的输出算子** | 用户定调：RSIMem 是**数据层**（决定"喂什么"），方法是**算子层**（自己决定"怎么改"）。若约束输出格式/搜索过程，等于修改了他们的方法，"方法在收窄输入后是否**自发**收窄搜索空间"这一假设就无法检验。因此：输入侧统一到 `FeedbackCondition` F0–F5；输出算子保持不动；"是否自发收窄"作为**后续实验假设**，不作为实现目标 |
| 2026-09-15 | 因上一条，**不扩展 `MethodUpdate` 的 patch 粒度字段** | `MethodUpdate`（`adapter_contracts.py:374`）描述"更新影响了什么"，属于**观测**；不需要描述"patch 是不是增量"，因为那由方法自己决定 |
| 2026-09-15 | **`ComponentRuntime` 定位为"作用域声明"，不是"输出格式约束"** | 用户定调：不得让它约束方法的输出格式。它可用于声明"方法作用于哪个 component × memory kind"，但**不接入 live 方法路径**。当前它本就未接线（消费者仅 `component_policy.py`、`memory/__init__.py` 再导出、1 个测试），保持现状即可 |
| 2026-09-15 | **输入侧中立层采用三分法** | 用户同意：`src/rsimem/memory/`（从 trace/operation 提纯"通道值"，纯函数）→ `benchmarks/past/adapter_contracts.py`（`FeedbackView` 按 per-condition allowlist 校验）→ 方法 adapter（包装成自己的请求形状）。方向始终是"方法适配框架" |
| 2026-09-15 | **`AdaMemFeedbackView.FULL_TRAJECTORY` 的语义不追溯修改** | 改动输入侧会改变 `request_digest`；为保证已冻结 run 的 digest 可比，F-condition 作为**新增字段**引入，`AdaMemFeedbackView` 保留为冻结协议的薄别名 |
| 2026-09-15 | **主实验与后续 RSI 实验的输入 = 纯 trajectory**：不提供 `memory_operations` 与 `memory_state` | 用户定调：方法只应看到"这个 task 执行的整个过程"，**不应看到我们打的 memory hook**。理由：把我们的 hook 事件放进方法输入，等于让 RSIMem 的观测变成方法的信息来源 —— 与其原始论文设置不可比，且"输入收窄是否有用"会与"我们多给了信息"混淆。已冻结的 Mem0+AdaMem 结果**不改**，由实习生按新代码重跑 |
| 2026-09-15 | **不得悄悄改变 `full_trajectory` 的含义** | `feedback_view` 字符串不变而内容变化 = "同名不同内容"，是最易出错的类型。应新增一个 view 标识（如 `trajectory_only`）以区分新旧 run，并让 `run_manifest.json` 能据此判别 |

## 8. Log（双方追加，最新在下）

| 日期时间 | 方 | 内容 |
| --- | --- | --- |
| 2026-09-15 | 审计方 | 建立本文档。清除了仅未跟踪的构建残渣（`build/`、`.tmp_pytest/`、`experiments/legacy/` 与 `tests/legacy/` 空壳、`src/rsimem/memory/backends/`、`src/rsimem/cli/__pycache__` 陈旧 pyc）；`git status` 保持 291 项不变。未修改任何生产代码。 |
| 2026-09-15 | 审计方 | 复核 L3 formal artifact（manifest/materialization/provider preflight/smoke admission 均 accepted，156 个 run 身份，`formal_progress.json` 缺失）。提出 5.2 的两个门禁问题。 |
| 2026-09-15 | 用户 | 决定暂不清理 `extraction_prompt_optimizer` 家族；其余 dormant 能力同样不做删除。 |
| 2026-09-15 | 审计方 | 固化第 2.1 节"不可删除的能力清单"与第 7 节"决策登记"；确认 `extraction_prompt_optimizer.py` 时间线（2026-08-28 引入 → 08-28~08-31 密集开发 15 提交 → 09-02 `e9f1c8f` 主动停止 → 09-15 `beb2f6c` 由 AdaMem 取代）。仍未修改任何生产代码。 |
| 2026-09-15 13:30 | 审计方 | 观察到主线 Agent 已提交：`beb2f6c`（12:46，269 文件 Stage 5 重构，**并把我那份审计台账一并提交**）、`f3e2306`（13:30，fix formal suite failure progress）。工作区由约 291 项未提交变为**干净**。已据此校准本文件第 2/4/5.2 节的过时事实；L3 门禁第 1 条更新为"manifest 绑定 `a77d7ff`，落后 HEAD 两个提交，启动前需重新冻结"。 |
| 2026-09-15 13:35 | 审计方 | 在 `f3e2306` 上重跑基线：**`875 passed in 130.83s`**（此前 `a77d7ff` 状态下为 `874 passed`；差异来自 `beb2f6c` 的测试目录重排与 `f3e2306` 新增的 36 行 formal-audit 测试）。第 3 节已记录两次实测。 |
| 2026-09-15 13:40 | 审计方 | 观测到主线 Agent 又提交 `dfe3d14`（docs record formal provider rejection）。主线仍在快速迭代，本文件任何状态引用前请重新 `git log` 核对。 |
| 2026-09-15 13:32 | 主线实验方 | 已生成并 provider-free materialize 与 `beb2f6c` clean revision 绑定的 26-family formal manifest（156 run identities）；随后提交 `f3e2306`，为 formal launcher 增加失败终态记录。完整测试实测 `875 passed`。cheap route 的两个独立正式 B0 attempt（`.../frozen_beb2f6c/provider_runs/` 与 `provider_runs_retry1/`）都在 `EP01_prior_case_recall / HermesNative_static` 因真实 PAST-Bench 请求的重复 HTTP 502/503、usage incomplete 而 `accepted=false`，无 B2 或后续 family 被接受。两份 progress 均已回写 `status=failed`，失败 artifact 保留且不得进入 aggregate。已更新 `docs/hermes_native_adamem_formal_admission_20260915.md`；当前 Stage 6 仅被 cheap provider 容量阻塞，下一次尝试必须以当时 HEAD 重新冻结 manifest 并使用新 output root。 |
| 2026-09-15 13:34 | 主线实验方 | 用户已明确授权改用“贵、相对稳定”的 `kuaipao.ai` API，不使用最贵 route。开始稳定-route preflight，并将以当前 HEAD `dfe3d14` 重新冻结独立 manifest/output root；不会复用 cheap-route failed attempt。当前 tracked worktree 无改动，只有用户创建的本协作文档未跟踪。 |
| 2026-09-15 13:37 | 主线实验方 | stable key 的 5-request preflight 未通过：前 3 次为 connection reset 或 60 秒无响应，后 2 次 HTTP 200 且 usage 完整。依据 Stage 6 provider 停止条件，不启动 full 26-family suite；此时 route 不能视为稳定。未创建新的 provider run artifact，也未切换到最贵 route。 |
| 2026-09-15 13:39 | 主线实验方 | 用户授权尝试备用 `https://coding.tu-zi.com/v1` route。开始与其他 route 隔离的连续 provider preflight；若未通过，不生成 formal run artifact 或替换既有失败 attempt。 |
| 2026-09-15 13:40 | 主线实验方 | 备用 route 的修正后 5-request preflight 为 **5/5 HTTP 503**、usage 均不完整，明确未通过。首次解析脚本的空 URL 被本地 `curl` 拒绝，未产生网络请求；修正解析后得到该真实结果。未创建 provider run artifact。 |
| 2026-09-15 13:44 | 主线实验方 | 用户要求将 stable route 的 client timeout 提高到 180 秒复测。5 次中 4 次 HTTP 200、usage 完整（17.19-53.26 秒）；第 3 次在 60.55 秒由 provider 返回 HTTP 504、usage 不完整。这表明 provider 自身仍有约 60 秒网关失败，延长 client timeout 没有消除它。当前标记为部分恢复、未达 full-suite admission；未启动新 batch。 |
| 2026-09-15 13:46 | 主线实验方 | 用户授权提高 transient-provider 重试成功率并运行一次 stable-route smoke，而非 full suite。将改动 Hermes retry 为可配置并以新 revision/manifest/output root 执行隔离 EP01 B0/B2 smoke；结果仍只作代码路径和 provider-capacity evidence，不进入正式 aggregate。 |
| 2026-09-15 14:01 | 主线实验方 | 已提交 `f2510bb`：`HERMES_MAX_RETRIES` 可在 1-8 间配置，默认仍为 3；focused tests 8 passed。为 stable route 创建 `outputs/hermes_native_adamem_stable_retry_smoke_20260915_f2510bb/` 的 clean-revision manifest/materialization，设置 retry=6、stream read timeout=180 后启动 EP01 B0 smoke。第 1 个 B0 replicate 已产生 `max_retries_exhausted` 和 incomplete usage，按 audit 必然不 accepted；为避免继续消耗 provider，停止该 batch、未启动 B2。partial provenance 与 `stable_retry_smoke_progress.json` 保留，不进 aggregate。 |
| 2026-09-15 14:03 | 主线实验方 | 用户报告 stable provider 已扩充 channel，并授权将 retry 上限提高到 10 后再跑一次 smoke。将提交新的 bounded retry cap、重新冻结 revision/manifest，使用新 output root 跑隔离 EP01 B0/B2；不复用 retry=6 partial artifact。 |
| 2026-09-15 15:18 | 主线实验方 | 用户确认 batch 内单个 replicate 可以单独重跑。当前 retry=10 EP01 smoke 的三个 replicate 都在人工停止前未写出完整 phase artifact，因此没有可复用的 2/3 成功样本。开始在未被审计方修改的 `experiments/replicate_batch*.py` 实现 attempt-resolution：失败 attempt 只读保留、每个 logical replicate 单独 retry、audit 从每个 logical replicate 的最终 accepted attempt 读取。 |
| 2026-09-15 15:22 | 主线实验方 | 已提交 `2e9624e`：单 replicate attempt 0/1、attempt-resolution、native/matched resolution audit；focused tests 12 passed。另复核审计方的纯-trajectory 未提交改动及关联 retry 代码，35 tests passed、`git diff --check` 通过。由于该改动将新 B2 的 `feedback_view` 变为 `trajectory_only`，下一次 smoke 必须等它作为独立 commit 冻结，不能在 dirty worktree 直接启动。 |
| 2026-09-15 15:30 | 主线实验方 | 已修复 retry-resolution audit 对旧 batch fixture 缺失 `run_id` 的兼容问题（`1cc4169`），并将审计方已完成的纯-trajectory 输入边界冻结为 `f3b5703`。全量测试 `880 passed`。下一步以该 revision 重新 materialize，按每个 logical replicate attempt 0 失败才单独执行 attempt 1，先完成 EP01 B0 resolution，再进入 B2。 |
| 2026-09-15 15:35 | 主线实验方 | 用户确认失败后可以只重跑对应的单个 logical replicate；沿用 `2e9624e` 的 attempt 0/1 + resolution 方案。发现新 `trajectory_only` 契约下 B2 dry-run 仍构造旧的 `outcome` 字段，正补回归测试并修复；此次失败 materialization root 保留为 rejected provenance，不复用。 |
| 2026-09-15 15:50 | 主线实验方 | 提交 `06835ad` 修复 B2 dry-run 的 `trajectory_only` 三字段 payload，并新增回归测试；全量 `881 passed`。新 manifest 在 `..._06835ad_r2/` materialize 成功（156 identities）。随后 EP01 B0 replicate 1 的两个 attempt 都在调用 provider 前因本地启动参数失败：attempt 0 使用相对 `past_bin`（`FileNotFoundError`），attempt 1 使用错误 registry（仅有 `hermes-luna`，没有 native launcher 所需的 `hermes`）。两者均保留为 provenance，未产生 provider 结果，也不进入任何 resolution/aggregate。下一轮使用 PAST 自带 `benchmarks/past-bench/configs/agents.yaml`，重新冻结/物化新 output root 后才开始有效 logical batch。 |
| 2026-09-15 16:00 | 主线实验方 | 使用正确的绝对 `past_bin` 与 PAST native registry 在 `..._06835ad_r3/` 重新冻结并 provider-free materialize（manifest accepted，156 identities）。EP01 B0 logical replicate 1 attempt 0 已进入真实 PAST 首个 episode（不是路径/registry/provider 立即拒绝），但调用环境在 300s 外层时限到达前终止，未写出 `sequence_results.json` 或 `attempt_result.json`；子进程已确认退出。该不完整 root 仅作 provenance，不进 resolution/aggregate；未启动 B2。要继续需在无 300s 外层限制的持久作业中从一个干净 logical batch 执行单 replicate。 |
| 2026-09-15 16:05 | 主线实验方 | 已在 `..._06835ad_r3/provider_runs_r4/` 启动持久后台 EP01 B0 logical replicate 1 attempt 0（正确的绝对 binary + PAST native `hermes` registry，`HERMES_MAX_RETRIES=10`）。当前已实际进入 EP01 第一个任务；首次 provider 调用约 114 秒后重试，trace usage 仍为 incomplete，尚无 `attempt_result.json`。严格保持 B2 与其余 replicate 未启动，直到此单 replicate 产生 accepted result 或可审计的终态失败。当前 revision 的 `compileall`、`git diff --check` 和 AST syntax/import audit 通过。 |
| 2026-09-15 14:20 | 审计方 | 用户定调「RSIMem 只做输入侧收窄，不干预输出算子」并已登记（第 7 节）。核实结论：**现有代码没有越界限制输出**——现存约束分三类且都正当：①方法自身语义（AdaMem 的 patch 形状、`by_character` 排序）；②协议作用域（B2 只改 `semantic × extraction`、5 条 protected root rules、extraction 只能 `FORM_CANDIDATE`）；③良构/安全（8000 字符上限、禁 `$`、artifact 必须可编译、必须返回 receipt id）。**不需要"解除输出限制"**。真正缺的是输入侧：见第 6 节新增的三条（F0–F5 未接线、输入组装无中立层、缺 `terminal_outcome`）。 |
| 2026-09-15 14:35 | 审计方 | **待实施变更（已登记，等主线空闲再动手）**：把 `build_pure_process_feedback` 的 `FULL_TRAJECTORY` 分支改为**纯 trajectory**——移除 `memory_operations` 与 `memory_state`。涉及文件：`experiments/adamem/adamem_runtime.py`（分支内容 + `operation_paths` 参数）、`experiments/adamem/adamem_launcher.py:64,372`（`_operation_paths` 及其调用点）、`tests/experiments/adamem/test_adamem_runtime.py:83`。**全部位于主线热区**，且主线正在跑 L3 B2 smoke（该 smoke 就走这条路径），因此**不在主线运行期间改动**。`build_feedback_request` 的 allowlist **保留** `memory_operations`（allowlist 是最大允许集，不是实际提供集）。 |
| 2026-09-15 14:45 | 审计方 | **用户明确授权立即执行**（"他们那个 smoke 无所谓结果的"）。开始实施"纯 trajectory"输入变更。**最终改动面（含审计与测试）**：①`src/rsimem/memory_systems/semantic/mem0_flat/adamem_adapter.py`（新增 `TRAJECTORY_ONLY`，`FULL_TRAJECTORY` 降级为只读兼容；allowlist 新增 trajectory 档）；②`experiments/adamem/adamem_runtime.py`（`build_pure_process_feedback` 去掉 `operation_paths`／操作解析／`outcome` 常量，并对非 `TRAJECTORY_ONLY` **fail-closed**）；③`experiments/adamem/adamem_launcher.py`（删除 `_operation_paths` 及调用点）；④`experiments/adamem/adamem_experiment.py`（`feedback_view_for_condition` 映射到 `TRAJECTORY_ONLY`）；⑤`experiments/adamem/adamem_validation_audit.py:65`（硬编码期望值 `full_trajectory` → `trajectory_only`，否则新 run 会被审计拒绝）；⑥三个对应测试文件。改完跑全量基线验证。 |
| 2026-09-15 15:00 | 审计方 | **「纯 trajectory」变更已完成并验证：`878 passed in 134.03s`**（基线 875 + 新增 3 个测试）。改动面：`adamem_adapter.py`、`adamem_runtime.py`、`adamem_launcher.py`、`adamem_experiment.py`、`adamem_validation_audit.py` + 3 个测试文件，共 9 文件（含本文件与审计台账）。**行为变化**：B2 的 updater 现在只收到 `{messages, tool_calls, visible_output}`——不再有 `memory_operations`、`memory_state`、`outcome`；`build_pure_process_feedback` 对非 `TRAJECTORY_ONLY` 视图 fail-closed，因此**新的 run 不可能再被标成 `full_trajectory`**。历史 run 不受影响（旧 `full_trajectory` 仍是可读的兼容档）。**主线注意**：任何在本次改动之后启动的 B2 run，其 `run_manifest.feedback_view` 会是 `trajectory_only`（此前是 `full_trajectory`）；`adamem_validation_audit` 已同步期望新值，因此**旧 run 不能用新审计重验**（这是有意的 fail-closed）。 |
| 2026-09-15 15:15 | 审计方 | 按用户要求同步更新 **`docs/implementation_handoff_checklist.md`**（主线 Agent 的工作依据）。新增四节/条目：①状态行下方加"输入边界"指针；②新增 **「输入侧契约（2026-09-15 起生效）」** 整节（只收窄输入、不约束输出算子；输入=纯 trajectory；`trajectory_only` 标识与两代不可混算；实现位置）；③「已完成基线」加注：那批 B0/B2 是 `full_trajectory`/`revision 2dec367` 的历史产物，不可与新 run 混算、不能用新审计重验；④Stage 4B 的 B2 定义块加注条件名是历史名；⑤Stage 6 §3 新增一条门禁：每个 B2 run 的 `feedback_view` 必须为 `trajectory_only`，否则隔离；⑥「更远期路线」新增 **「输入侧统一（做分析实验前的必要前置）」**（F0–F5 阶梯现状、需把 `build_pure_process_feedback` 提到中立层、主实验不对应任何一档的警告）与 **「假设检验（不是实现目标）」**（只读度量的口径）。checklist 由 354 行增至 428 行，未改动任何既有结论或勾选状态。 |
| 2026-09-15 16:05 | 审计方 | **EP01 B0 attempt-00/01 失败根因复核（主线下一步可直接采用）**。当前无进程在跑，最后活动 15:45；`..._06835ad_r2/provider_runs/ep01-b0-replicate-01-attempt-0{0,1}/attempt_result.json` 均为 `accepted=false`、`status=infrastructure_failure`（`FileNotFoundError` / `CalledProcessError`），**未产生任何 provider 结果，零配额消耗**。①**attempt-00 = 相对 `--past-bin`**：`adamem_launcher._past_command` 把 `str(past_bin)` 直接放进命令行，而 `subprocess.run(cwd=past_root)`，相对路径会相对 `benchmarks/past-bench` 解析 → `FileNotFoundError`；**必须传绝对路径**（如 `/…/RSIMem/.venv/bin/past-bench`）。②**attempt-01 = registry 错误**：`configs/agents.yaml` 只有 `hermes-luna`，而所有 RSIMem run 都用硬编码的 `--agent hermes`，需要 registry 中存在名为 `hermes` 的条目。**决定性证据**：把两个候选 registry 的 sha256 与历史 run_manifest 的 `registry_digest` 对比——`benchmarks/past-bench/configs/agents.yaml`（`1fbdf1b8…`，其 `hermes:` 在 `:141`）匹配 **740/740** 个历史正式 run；`configs/agents.yaml`（`9feb617a…`）**零匹配**。故「改用 PAST 自带 registry」这条下一步已被证据确认。③附带确认：单 replicate retry 机制**工作正常**（attempt-01 的 `retry_of` 指向 attempt-00、同一 `run_id`、逐 attempt 独立 `attempt_result.json`、两者均保留为 rejected provenance）。 |
| 2026-09-15 16:10 | 审计方 | 注意到本文件 Log 时间**顺序被打乱**（双方并发追加导致 15:18–15:50 的主线条目排在我 14:20–15:15 的条目之前）。不影响内容正确性。建议：新增一律**只在文件末尾追加**，不要锚定中间行插入；需要修序时由一方一次性重排。 |
| 2026-09-15 16:40 | 审计方 | **按用户指示暂停 provider 实验，并在 checklist 中新增「并行轨」。** 起因：API 当日不可用（cheap/stable/备用 route 与多档 retry、timeout 均未达 admission）。checklist 变更（441 → 575 行）：①状态区新增「执行状态」段，明确 **Stage 6 provider full run 暂停**，暂停期间执行并行轨，且**暂停不等于改协议**（`experiments/adamem/*` 行为路径保持冻结）；②Stage 6 §3 标题改为「暂停：等待 provider 恢复」，写入**三条恢复条件**（5/5 preflight 全 200 且 usage 完整；HEAD 与冻结 manifest 一致，必要时重新冻结 manifest 与新 output root；不复用失败 attempt）以及**两个本地参数要求**（`--past-bin` 绝对路径、`--registry` 必须用 `benchmarks/past-bench/configs/agents.yaml`，附 740/740 digest 证据）；③新增整节 **「并行轨：不需要 provider 的适配与调研」**，含 P0 候选方法调研（带统一 rubric，并已列出 Recuris / MemQ 两个候选与重点核实项）、P1 方法接口定义、P2 C 类缺陷修复清单（C1–C7）、P3 框架接线审计决策、P4 输入侧统一（**硬性前置：须证明 `request_digest` 逐字节不变**）、以及并行轨验收条件。**主线注意**：P0/P1 是为 L4 做前置，不改现有路径；若任何人要动 `experiments/adamem/*`，须附 digest 不变量证明。 |
| 2026-09-15 16:45 | 审计方 | 补充：Recuris（arXiv `2608.24876`，**Gen-Verse——与 PAST-Bench 同一组织**）与 MemQ（arXiv `2605.08374`，Q-Learning over **Provenance DAGs**）已作为 P0 的已知候选写入 checklist。**初步判断（待论文核实，不作为结论）**：Recuris 的自述（"evolving its memory instead of its weights or its prompt"、"locates each failure in one component"、"deterministic validation gate on paired held-out evidence"、"instead of nudging a monolithic prompt from outcomes alone"）与 RSIMem 的定位高度重合，且可能因与 PAST-Bench 同源而集成成本最低；MemQ 的 provenance DAG 与我们的 `operation_graph.py` / `provenance_joins`（F4）直接相关，但需核实 Q-learning 是否引入可训练参数而违背"不更新基座参数"前提。**两者都必须实际读论文后再下结论。** |
| 2026-09-15 17:20 | 审计方 | **已读 Recuris 源码（`/mnt/20t/xubuqiang/Study/Recuris`，72 py 文件 / 29k 行），并据此重写 checklist（578 → 510 行）。** 关键发现（有文件依据）：①`src/recuris/fingerprint.py` 的 `Fingerprint` 是 **harness 插桩计数器**（`ground_covered`/`write_review_bounce`/`oracle_blocked`/`deliverer_error` 等，全部在 `runtime.py`/`grounding.py`/`confirmation.py` 里 bump），**不在模型可见轨迹内**，但它**是 meta-agent 的输入之一**（`metaagent/downstream.py:187-206` 的 `Results`：matrix + fingerprint + failing + trajectories + failure_details + failure_owners）；②其 docstring "A run whose score moved but whose fingerprint shows zero mechanism activity is **VARIANCE, not effect**" 与我方 C1 缺陷是同一教训；③`failure_details` 来自 grader 的 `reward_info`；④他们的消融轴是 `bare/m0/tta`（记忆有无/是否更新），**没有反馈通道消融**。**结论**：L4 不能用"只给纯 trajectory 让其内部结构化"（缺料），正确做法是**用 F 档显式控制供给**；P0 的任务因此改为"**Recuris 诊断器能接受的最小输入是什么、替换成我们的 F 档后表现如何**"。 |
| 2026-09-15 17:25 | 审计方 | checklist 重写内容：§2 框架定义（规范，长期有效）、§3 输入侧契约（`trajectory_only` + F0–F5 + 两个坑）、**§4 新增战略节**（与 Recuris 的覆盖度诚实评估、四件他们结构上做不到的事、定位"仪器 vs 器件"、论文骨架 5 条、P0 调研问法）、§5 已完成并冻结（Stage 4A/4B/5 压缩为结论级摘要 + 三组 baseline + Mem0+AdaMem 记忆 + 主表指针 + 范围边界）、§6 并行轨 P0–P4、§7 Stage 6（暂停 + 恢复条件 + 两个参数要求 + 执行清单）、§8 更远期路线、§9 变更记录。**旧的 34 个未完成项已逐条核对，无遗漏**；原 `[x]` 历史记录转为 §5 的结论式摘要（完整历史见 git）。基线更新为 **`881 passed in 135.99s`**（`06835ad` 实测）。 |
| 2026-09-15 18:20 | 审计方 | **Phase A（方法调研 + 覆盖度分析）完成，产出 `docs/lifecycle_design_v2.md`（404 行，新文件）。** 调研方式：自己读 Recuris 源码（`spi.py` / `events.py` / `skillmemory.py` / `plan_schema.py` / `fingerprint.py` / `grounding.py` / `deliverers.py` / `builtin/` / `docs/*`）+ 两个子代理做文献（7 个方法：MemEvolve / ALMA / EvolveMem / MemPro / MemCoE / Janus / Recuris，另 MemQ 深读）。**核心结论**：v1 六组件在"操作记忆内容"上完备（且是文献原子操作分类的超集），但缺 ①**层 2（campaign lifecycle）**——7 个方法里 4 个的主贡献是"改记忆系统规格本身"；②**memory-creation provenance 边**（MemQ 核心机制，我们两端都有、join 没有）；③**资源遥测通道**；④**更新过程记忆**（`grep lesson/changelog/regression` 本仓库零命中）。另发现 **MemQ 在失败路径上把 gold answer 喂进反思提示**，违反我们的 `_FORBIDDEN_KEYS` 边界——这**验证了我们的证据边界是真实贡献**，同时是集成障碍（须作为声明过的变体）。**⚠️ 主线注意**：设计中的 §2.5（放开 `ComponentPolicy` 对四个组件的限制）会碰 `component_policy.py`，属于主线区域；执行前必须在本文件登记。 |
| 2026-09-15 18:25 | 审计方 | `docs/lifecycle_design_v2.md` 的九个工作包（W1–W9）已按依赖排序，**W1–W8 全部不需要 provider**，可直接在并行轨执行；W9 是 provider 恢复后的 L3。每个工作包的验收统一为：全量 pytest（基线 `881 passed`）、`compileall`、`git diff --check`、且**不得改变主实验输入 `request_digest`**。文档末节列出了 4 条"实现前必须定清"的未决事项，以及全部 `[A]`/`[S]` 级证据的薄弱点（子代理**取不到 arXiv 全文**，方法细节来自 README 与代码，论文消融表未读）。 |
| 2026-09-15 19:10 | 审计方 | **首个离线实证完成（零 provider 消耗）**，已写入 `docs/lifecycle_design_v2.md` §3.6（层 2 方法提案：M1 无余量弃权 / M2 按签名校准门槛 / M3 检索式收窄）与 §3.7（实证）。数据：冻结的 `adamem_mem0_full_trajectory_26family_20260912`，78 个 B2 run，58 个真正更新（有害 9 / 有益 14 / 无变化 35）。**三条结果**：①**M1（基线满分 → 弃权）有效且数学必然**，拦 14 个、拦对 2 个有害、**误杀 0**，反事实 +0.0215 → +0.0231（+0.0016）；门槛 0.95 与 1.00 同结果、更低门槛开始误杀 → 不像过拟合。②**"按 family 声明面拒绝"被证伪**：拦 39 个、拦对 7、**误杀 12**、总体 **−0.0170**。原因是 `expected_persistence_signal` 只声明任务被设计成考察哪种机制，而运行时 agent 所有记忆通道都开着。③⭐**失败签名预测的是"方差"而非"方向"**：`prefix` 无 mutation 组危险率 26.3%（基线 15.5%，2.5× 富集），但该组内有益更新幅度（+0.0896）几乎是有害（−0.0470）的两倍 → 拦整组净亏；**正确用法是提高验收门槛而非拦截**。 |
| 2026-09-15 19:12 | 审计方 | **⚠️ 主线必须处理：`not_applicable` 闸门复核**。结论②直接冲击 L3 协议——HermesNative 路线当前对 **19/26** 个 family 判 `not_applicable`（跳过其更新），按实证该闸门**可能在丢弃真实收益**。已写入 `docs/implementation_handoff_checklist.md` §7.1 作为**第四条恢复条件**，含三个备选（保留 / 放宽为仅 `mechanism_fired=false` 才判 / 改为"改而不拒，仅记录标签"）与同步要求（改后须更新 `_native_semantic_extraction_applicable`、`audit_native_batch` 期望，并重跑 materialization）。**L3 尚未启动（provider 阻塞），因此现在改来得及。** |
| 2026-09-15 19:15 | 审计方 | 方法学边界已随实证一同记录：样本量小（58 次更新、**仅 9 次有害**，测了 7 个特征 → 多重比较风险）；**冻结数据没有验收门**（AdaMem 协议是"提了就改"），故 **M2 无法离线检验，必须前瞻实验**；因此**冻结数据能提供的信息已基本榨干**。此外实证显示 `updater` 的 token/延迟**无区分度**（有害中位 260 vs 有益 235），已排除该特征。 |
| 2026-09-15 19:55 | 审计方 | **回答用户提问「为什么 L3 对 19/26 family 判 `not_applicable`」并顺带**修正**了昨晚的实证口径。机制：`experiments/adamem/adamem_launcher.py:64 _native_semantic_extraction_applicable()` 唯一的判据是 `{所有 episode 的 expected_persistence_signal} == {"memory"}`（`:78`）；不满足则由 `:358` 走 `AdaMemPolicyReceipt.not_applicable()`（`adamem_runtime.py:279`，reason_code `semantic_extraction_surface_unavailable`），**updater LLM 根本不被调用**，suffix 以无策略状态重跑，`policy_binding.json` 记 `binding_source=not_applicable / adamem_policy_applied=false`。实测 26 family：**7 个可适用，全部是 `semantic-targeted` 类的 SM01–SM07**；**19 个不适用，全部是 `cross-workflow` 类**，构成 = 10×`skill` + 3×`session_search` + 3×`{session_search,skill}` + 3×`{mixed,skill}`。⚠️ **注意该切分与 benchmark 的 category 完全重合** → 闸门实际等价于「这个 family 属于哪个块」，不是逐个 family 的判断。 |
| 2026-09-15 19:58 | 审计方 | **口径修正（重要）**：昨晚记录的「误杀 12 个有益」实为 **14**（判定阈值 `\|delta\|>0.01`；阈值取 0 则 11 有害/17 有益）。已同步修正 `docs/lifecycle_design_v2.md` §3.7 与 checklist §7.1，并**写明阈值**——这个数字对阈值敏感，不写阈值不可引用。`−0.0170` 复核后精确为 **−0.0171**，原记录成立。 |
| 2026-09-15 20:00 | 审计方 | ⭐⭐ **本轮最重要的发现：`not_applicable` 闸门的问题比"误杀"严重得多——它选中的变量与收益反相关。** 按声明信号分组（78 replicate / 58 更新）：`memory` 组（**闸门放行**）7 family、基线 B0 均值 **0.849**、更新净收益 **+0.0129**；`skill`/`session_search`/`mixed` 组（**闸门跳过**）19 family、基线 **0.583**、净收益 **+0.4803**。**闸门恰好保留了唯一一组"改了也没用"的 family，丢掉了唯一一组"确实有用"的 family。** 逐 family 看 Δ 与基线的单调关系远比与信号的关系干净：B0∈[0.29,0.47] 的 family 得 +0.065/+0.125/**+0.264**；B0=1.000 的 3 个（SM03/SM04/SM06，全在 `memory` 组）得 **0.000/−0.023/0.000**。这与结论 1（M1 无余量弃权）完全一致 → **预测有效性的变量是"基线余量"，不是"声明机制面"**；在这套 suite 上两者系统性反相关（`semantic-targeted` 块是 baseline 强项，`cross-workflow` 是长任务）。**方法学含义：层 2 的正确替代不是"改判 applicable"，而是改用余量/校准量做准入**——已在 checklist §7.1 记为「备选 3 优于备选 2」。 |
| 2026-09-15 21:10 | 审计方 | ✅ **用户指示并已实施：删除 `not_applicable` 闸门（备选 3「不干预输出决策」）。** 用户原话：「凡是这种 rsi 的方法，我们其实都不应该限制他们的输出决策」。**改动**：`adamem_launcher.py` 的 `_native_semantic_extraction_applicable`（bool 闸门）→ `_declared_persistence_surfaces`（**纯标签**，返回 `(surfaces, complete)`）；删除 `run_trajectory` 的 not_applicable 分支与 not_applicable `policy_binding` 分支；`run_manifest.json` 新增 `declared_persistence_surfaces` / `_complete` / `declared_surface_is_semantic_only` / `output_decision_gate:"none"`；**删除** `AdaMemPolicyReceipt.not_applicable`（outcome 词表收敛为 `{updated,no_update,static}`），原地留注释说明为何不得复活；`hermes_native_smoke_audit` 改为**反向断言**（新常量 `DECLARED_METADATA_ABSTENTION_REASON`，一旦出现声明面弃权即 fail-closed）；两个正向测试改为「声明面只是标签」测试，preflight 的 not_applicable 接受测试改为**拒绝**测试。 |
| 2026-09-15 21:12 | 审计方 | **关键安全性质：对已执行过的 run 零行为改动。** 原 `policy_path` 条件是 `policy_updated or (native_hermes and native_semantic_applicable)`，新条件是 `policy_updated or native_hermes`——对原先 7 个 applicable family（`native_semantic_applicable=True`）两者**恒等**，因此那 7 个 family 的 `request_digest`、feedback 内容、suffix 行为**完全不变**；受影响的只有原先被闸掉的 19 个 family（它们此前根本没有 update attempt）。`run_manifest.json` 新增字段不参与 `compare_run_manifests` 的身份集，也不被任何 reader 摘要，故不影响既有审计。 |
| 2026-09-15 21:14 | 审计方 | ⚠️ **实施中踩到并修掉一个自指的坑（值得记住）**：我第一版把标签函数写成会在「family 未声明 persistence signal」时 `raise`，结果立刻打挂了非 native 路线的合法 run（`test_static_manifest_uses_one_complete_family_manifest`）——因为原闸门有 `not native_hermes or ...` 短路，从未在 mem0-flat 路上跑过这个校验。**教训：让 benchmark 元数据中止一次运行，本身又是一道输出侧闸门。** 已改为永不 raise，改为记录 `declared_persistence_surfaces_complete`。这正是新不变量 §1.1 的推论，已一并写入两份文档。 |
| 2026-09-15 21:16 | 审计方 | **新不变量已制度化**：`docs/implementation_handoff_checklist.md` §3.1.1（含禁令原文、允许/禁止的 `not_applicable` 来源对照表、实测依据、代码落实位置表、以及「新增 RSI 方法时的检查项：grep 其 launch 路径是否存在『读 benchmark 元数据 → 决定是否更新』的分支，有则必须先删再接入」）与 `docs/lifecycle_design_v2.md` §1.1（设计级硬不变量）。**验收：全量 pytest `881 passed in 136.75s`（与基线一致，零回归）、`compileall` 通过、`git diff --check` 干净。** |
| 2026-09-15 21:18 | 审计方 | ⚠️ **遗留给主线的两条**（已写进 checklist §7.1 复选框）：① 现有 materialization 产物 `outputs/hermes_native_adamem_stable_individual_retry_smoke_20260915_06835ad_r2/` 仍带 `binding_source=not_applicable`，属**旧闸门世代**，须重跑 `hermes_native_formal_materialization`，且**不得与闸门后产物混算**（口径同 §3.3 两代 artifact 规则）；② L3 启动时须确认新 run `run_manifest.output_decision_gate == "none"` 且 26/26 family 都有真实 update attempt，`not_applicable` 计数必须为 **0**。 |
| 2026-09-15 22:05 | 审计方 | **回答用户两个战略问题，产出 `docs/paper_positioning.md`（新文件）。** 用户问：①打算接哪些 RSI 方法、两层结构能否给它们足够信息；②论文卖点什么才能在 RSI 火爆的情境下高影响，且要「通用、与现有方法交叉而非重复」。**Q1 答案**：给出**信息闭合判据**（方法可运行 ⟺ 其更新算子消费的每样输入都在 F0–F5 或某个已声明层 2 通道内），据此把 8 个方法过表——**三个缺口 B/C/D 各自被 ≥2 个方法独立要求**，所以「要跑的名册恰好就是迫使层 2 存在的集合」，层 2 是被名册逼出来的而非先有设计。名册分三档：**Tier 1 完全不需要接新方法**（AdaMem @ F1 vs F2 的反馈消融 + 有/无验收门），Tier 2 = Recuris + MemQ + 一个工具型方法，Tier 3 只讨论。**⚠️ 新推论（用户需要拍板）**：`update_budget=1` 是 AdaMem 的协议形状而非框架不变量；若框架固定它，就是用另一种方式替方法决定输出，与刚删的 `not_applicable` 同类（Recuris 是 4 轮 × 1400 模拟）。解法是「固定测量协议、放开方法日程」，但这使**缺口 C 资源遥测从 nice-to-have 升级为头条实验的前置条件**（否则跨方法在等轮数下不公平、等日程下不可能）。**Q2 答案**：不能卖"框架/证据层"（§4.1 已覆盖 + 工具论文低影响）；建议卖两条腿——**A 反馈通道是一等变量**（0/8 方法做过消融；MemQ 注入 gold answer 是领域不重视边界的反证）+ **B 验收决策用错了变量**（−0.0171、16% 有害、变量与收益反相关）。**正交性可证明**：8/8 方法都能采纳而不改自身核心主张。论文骨架**重排为"先纠正性主张、后工具"**，否则是工具论文。 |
| 2026-09-15 22:40 | 审计方 | **⚠️ 名册来源审计：8 个方法里 3 个没有任何标识符，不可下载。** 用户要求列出缺源码的项目。核实结果：**已有源码** = AdaMem（`2606.21144` / `galaxyChen/AdaMem` / `Study/AdaMem`）、Recuris（`2608.24876` / `Study/Recuris`，本地 remote 是 fork `Xubqpanda/Recuris`，但 commit 作者是上游 Yu Zhaochen / Ling Yang，**确认非本组工作**）、**MemEvolve（`2512.18746`，`bingreeky/MemEvolve`，`/mnt/20t/xubuqiang/MemEvolve`——早就 clone 了，一直没被计入）**。**待下载** = MemQ（`SII-MemQ/MemQ`）、MemPro（`wanghai673/MemPro`）；**EvolveMem（`2605.13941`）未找到公开仓库**。**无标识符 = ALMA / MemCoE / Janus**：全 Study 树 grep 无 arXiv 号/URL/bib 条目/源码，只存在于我们自己的文档里；调研子代理受沙箱 DNS 限制取不到 arXiv 全文，**存在名称记错或整条虚构的风险**。**另修正一处撞名**：arXiv `2604.10923` 是 **Mem²Evolve**，与本地 MemEvolve（`2512.18746`）是两篇不同论文；调研里"三目标 Pareto"描述匹配**本地那篇**（README 有 `--use-pareto-selection`）→ 该行证据可从 `[A]` 升为 `[V]`。**对层 2 论证的影响**：缺口 D 原以 Recuris + Janus 为据，去掉 Janus 后仍有 Recuris 单一独立来源 → **层 2 结论不变**；但 `docs/paper_positioning.md` §5.2 表里涉 ALMA/MemCoE/Janus 的行已标注不得单独作为依据。 |
| 2026-09-15 23:10 | 审计方 | **用户定调：实验先不跑，本轮聚焦「架构设计 + 论文大方向」。** 已确认 provider 已恢复（5 个 key 中 4 个可用：`coding.tu-zi.com` + 3 个 `kuaipao.ai`，`dmxapi.cn` 401 失效）——但按用户指示**暂不启动 L3**。另核实：**L3 无 CLI**（`hermes_native_formal_launcher` / `materialization` 均零 `__main__`，只有库函数），这是关键路径上的硬堵点，待恢复实验时须补；历史同类跑（26 family × 2 条件 × 3 replicate）**墙钟仅 4.3h**、单批中位 4.7min → 时间不是瓶颈，**写作才是**。 |
| 2026-09-15 23:12 | 审计方 | **MemQ 全文精读完成（子代理，全带定位）→ 三处修正。** ①**MemQ 是 F4 不是 F3**：消费终局 reward + trajectory **+ 每次任务的检索集 ID 与 provenance 父子边**（§4.3, `memq/service/memory_service.py:697-803`）；且**缺 F4 时 `compute_bellman_td_and_accumulate` 静默产出零边**→ 退化成 γ=0 单步 EMA 而**结果看起来仍然跑过了**。②**撤销一条论据**：早先"MemQ 在失败路径把 gold answer 喂进反思提示"**全文精读未能证实**，原为 `[A]` 级 → 已从 `docs/paper_positioning.md` 移除，在有人读 `memq/service/updater.py:208-222` 确认前不得引用。③**MemQ 无验收门**（ΔQ 无条件 flush，阈值是固定 config 常量，held-out 只用于报告不用于接受）→ 正面支撑卖点 B。另：适配成本 **6–8 文件 / 3–4k LOC**，且官方仓库按论文是 `jwliao-ai/MemQ`（用户下载自 `Xubqpanda/MemQ`，须核对是否同源）；仓库是 MemP/MemRL 合并基座（docstring 写 "Memp"、CLI 写 "MemRL"）。 |
| 2026-09-15 23:15 | 审计方 | ⭐ **新架构原则（由 MemQ 逼出）：信息闭合必须可执行且 fail-closed。** F 阶梯回答"框架**能供给**什么"，需新增对称的一面回答"方法**要求**什么"（`required_feedback_level`/`required_channels`），审计器比较二者，`required ⊄ supplied` → **拒绝出结果或产出显式 `information_starved` 记录，绝不静默降级**。没有这条，跨方法"同一边界对比"不成立（你以为在 F2 比两个方法，其实一个已在内部空转）。实现成本极小但是论文贡献 3/4 的**合法性前提**。已写入 `docs/paper_positioning.md` §5.2.1。 |
| 2026-09-15 23:18 | 审计方 | ⚠️⚠️ **M2 被自己的数据推翻，已修正（设计文档 §3.6.1）。** ①**按签名的原始方差在 n=58 下估计不出来**：签名=声明面→5 组(最大 24, 中位 9)；声明面×B0桶→11 组**0 个 ≥10 样本**(中位 6)；family→26 组最大 3。**签名粒度本身是架构约束**。②**更严重：方差单独不能当门槛**——`skill` 组 sd 最大(0.1180, 3.9× 于 `memory` 的 0.0306)，**但其均值也最大(+0.0463)**；"高方差→提高门槛"会砍掉唯一真正赚钱的组，**这是 §3.7 结论 2 那个 −0.0171 换个变量重犯**。**正确形式：门槛设在 Δ 的下置信界**（`mean − k·sd/√n > 0`）：`skill` LCB=+0.0011(接受)、`memory` LCB=−0.0118(拒绝)。每组只需 mean+sd 两个量，**n≈10–25 可算**。⚠️ 诚实边界：事后得出须前瞻验证；`skill` 是**贴地过线**；n=3 的组无法判定，需池化或层叠收缩。 |
| 2026-09-15 23:40 | 审计方 | **三篇全文精读全部完成（子代理，全带页码/行号定位），整合判决写入 `docs/paper_positioning.md` §5.6。** **MemPro = 不可接（出局）**：更新器根本不在仓库里——select/edit/debug/evaluate 循环外包给外部 `codex` CLI（`scripts/run_evolution.py:41-52`，`shutil.which("codex")`），十个 agent 工具（LogReader/CodeEditor/DebugRunner/…）**只以名字存在于论文提示词 Fig.12-14，仓库全局 grep 零实现**；`registry/versions.json` 的 train/test score 全是 null，`runs/`、`analysis_notes/` 只有 `.gitkeep`；Launcher 只支持 LoCoMo。**EvolveMem = 唯一值得接的外部方法**：子代理**用 stub LLM 端到端实跑通 2 轮**并写出 `results/round_0/raw_results.jsonl`（真实现，34 py / 17.4k 行）；**有固定验收门** `acceptance_threshold=0.003`（`evolution.py:208`），拒绝即回退 best-so-far 并把**最近 12 次 ACCEPT/REJECT 尝试史**回灌进诊断提示（`evolution.py:566-577,613`）→ **正是卖点 B 的完美对造组（固定 δ vs 我们的校准下置信界）**；**不需要宿主插桩**（过程事件全自产），只需 `llm_call`+`initial_memories`+`qa_pairs`+grader → **F3，现有阶梯直接覆盖**。⚠️ 硬代价：门在**同一评测集**上比较（无独立验证集、无配对检验）→ **其报告增益部分是选择效应**；每轮 200 次带评分 QA 调用（15–20 min/sample）；跑 LoCoMo/MemBench/LongMemEval，**不跑 PAST-Bench**（需写 `BenchmarkAdapter` 或把消融搬到 LoCoMo）。**MemQ 本轮放弃**（需缺口 B + 3–4k LOC）。**另修正身份**：`SimpleMem` 与 `EvolveMem` **是两篇不同论文同一个仓库**（SimpleMem 是 EvolveMem 的参考文献 [13]，作者 6/7 重叠，EvolveMem 代码由 EvolveMem 作者本人 commit 进 SimpleMem 仓库）。 |
| 2026-09-15 23:45 | 审计方 | ⭐⭐ **精读副产物，本轮最有价值的论文级证据：全领域都没有为自进化记账**（全部 `[V]`）。①**验收门的三种形态全都不校准**：AdaMem **无门**（提了就改）／MemQ **无门**（ΔQ 无条件 flush，阈值是固定 config 常量）／MemPro **无代码门**，只有提示词里的**定性判断、没有任何数字**（Fig.14 p.20）／EvolveMem **固定 δ=0.003**，在**同一评测集**上比较（`delta = overall_f1 - best_f1`，**无独立验证集、无配对检验**）→ **没有任何一个方法从历史证据校准门槛**。②**自进化的成本被系统性抹掉**：最极端的是 **MemPro 明确把演化调用排除在成本外**——"Token cost is computed over task-time inference only and **excludes offline evolution calls**"（A.5 p.13），而它恰恰是"把整个记忆系统当作可演化程序"的方法；其仓库用量统计函数 `make_usage_stats`/`approx_tokens_from_bytes` **定义了但从未被调用**，且 `best_versions/.../research_agent.py` 里该插桩**被删掉**（只剩孤儿 `_sum_usage_dicts`）。MemQ 论文**只字未提**成本（仅一句 `O(|Aj|·D)` 复杂度）。③**门在评测集上选** → 报告数字含选择效应。**这三条共同支撑卖点 B + 缺口 C，且每一条都有页码/行号可查**——比"框架/证据层"的定位有力得多。**新增可引用的方法学批评**：EvolveMem 的"同一评测集定门"是可写进论文的具体缺陷。 |
| 2026-09-16 00:15 | 审计方 | ⚠️ **更正一条我自己上一条汇报里的错误**：我曾说"本地 `MemEvolve` 一个 Python 文件都没有"——**那是我把包含代码的目录排除掉了**。事实：仓库根只有 3 个 tracked 文件（LICENSE / README.md / .gitignore），但 **MemEvolve 的实现就在 `Flash-Searcher-main/` 里**——README:251 原文 "This work builds upon and adapts code from: **Flash-Searcher** ..."，且该目录含 `EvolveLab/`（统一记忆代码库，9,774 行）与 `MemEvolve/`（元演化核心，4,853 行，含 `core/auto_evolver.py`）。**所以 MemEvolve 源码确实在本地**，我最初的判断是对的，中间那句"没有代码"是错的。已把纠正指令发给正在核实的子代理。 |
| 2026-09-16 00:20 | 审计方 | ✅ **缺口 C 的证据基础已补上：MemEvolve 的 Pareto 三目标确认为 `(accuracy, total_tokens, execution_time)`。** 定位：`MemEvolve/core/auto_evolver.py:623-679` `_pareto_select_top`，docstring 原文 "Primary objective: Task success rate (accuracy...); **Secondary objectives: Computational cost (total_tokens, lower is better), execution time (elapsed_time, lower is better)**"；`dominates()` 在 675-677 行对 tokens/time 用 `<=` 判优。且 `evolve_cli.py:677` 说明默认（非 Pareto）路径是 **"accuracy+token sorting"** → **成本在 MemEvolve 里是一等目标而非仅报告**。**结论：缺口 C（资源遥测）的正当性成立**（MemEvolve 独立要求 + 我们实测"全领域不记账"）。 |
| 2026-09-16 00:25 | 审计方 | ⭐⭐ **战略级发现：F 阶梯有天然插入点，跨算子消融成本从"每方法数周"降到"一个适配器"。** `EvolveLab/base_memory.py:10` 定义公共接口 `BaseMemoryProvider`，只有 3 个方法（`provide_memory` / `take_in_memory` / `initialize`）；`EvolveLab/memory_types.py:102` 的 `TrajectoryData = {query, trajectory, result, metadata}` —— **字段恰好对应 F 档位**（只填 `result`=F1；再填 `trajectory`=F2；再往 `metadata` 放过程事件=F3）。而 `take_in_memory` 是**所有 provider 的唯一写入漏斗**。`MemoryType` 枚举里已实现 **14 个**记忆更新器（`memory_types.py:26-39`），provider 文件 296–1806 行不等（`lightweight` 1806 / `cerebra_fusion` 1601 / `memfactory` 976 / `agent_kb` 804 / `evolver` 687 / `memp` 507 / `expel` 447 / `mobilee` 409 / `skillweaver` 389 / `dynamic_cheatsheet` 364 / `voyager` 349 / `generative` 321 / `agent_workflow_memory` 318 / `dilu` 296）→ **LOC 量级说明是真实现**（子代理正在逐文件核实真伪）。**⇒ 一个适配器 = 受控反馈档下的 14 个算子。** ⚠️ **诚实限定**：这 14 个是**记忆架构**（检索/摄入策略），**不是 RSI 自进化方法**，只能支撑"反馈通道对多种记忆更新算子是否重要"，**不能替代 RSI 方法名册**。 |
| 2026-09-16 00:28 | 审计方 | ⚠️ **定位修正（必须记住）：MemEvolve 的 `auto_evolver` 本身就是层 2 方法**——它演化的是**记忆系统规格本身**（用 `(accuracy, tokens, time)` Pareto 选优），即 campaign 级演化。**所以层 2 的卖点不能写成"campaign 级演化"（他们有了），只能写成"证据契约 + 校准 + fail-closed 信息闭合"。** 这与 §4.1 的诚实清单一致，但此前没有明确到"层 2 也被部分覆盖"这一层。 |
| 2026-09-16 00:30 | 审计方 | **产出 `docs/layer2_architecture.md`（层 2 架构规格，新文件）**：§1 职责边界；§2 三个一等契约（`CampaignLedger` / `MemoryCreationProvenance` / `ResourceSample`，各附 dataclass 签名与 `[V]` 依据）；§3 **新原则：信息闭合必须可执行且 fail-closed**（含 `InformationRequirement` + `audit_information_closure` 签名；依据是 MemQ 缺 F4 时静默产零边）；§4 `AcceptanceRule` 接口 + 四个实现（NoGate / FixedThreshold / M1 / M2-LCB）；§5 **签名粒度受样本量约束**（campaign 必须跨 family 池化 → 这才是"层 2 是 campaign 层"的定量理由）；§6 更新日程是方法输出决策；§7 **F 阶梯插入点**；§8 与现有代码映射（标注哪些属主线区域须登记）；§9 五个未决。另把三份精读报告归档到 `docs/method_extractions/`，清理并 gitignore 子代理的原始论文文本（7MB）。**验收：`compileall` 通过、`tests/experiments` 70 passed。** |
| 2026-09-16 01:20 | 审计方 | **用户纠偏（重要）：「L3 其实还没想好，也不一定核心卖点就是验收决策，可以把所有 RSI 方法跑完再决定」。** 我接受，并**确认这正是我自己刚犯的错**：我先前宣布「M2 按签名校准门槛是核心差异点」，**之后**才实现并回放，结果**它被我们自己的数据证伪**（接受 3/58、误杀 13 个有益、均值 +0.0011 vs 无门 +0.0219）。根因不是公式错而是样本量不足（n=24、sd=0.118，统计上无法断定该签名期望为正）。**已把全部文档降级为候选**：新增 `docs/l3_thesis_options.md`（判决表，权威）；`paper_positioning.md` Status 改为「候选论点；未锁定」并在开头指向判决表；`layer2_architecture.md` §4 把 M2 标为「已实现的反例」。 |
| 2026-09-16 01:25 | 审计方 | ✅ **本轮实证资产（可复现，非一次性脚本）**：新增 `src/rsimem/campaign/acceptance.py`（`AcceptanceRule` 接口 + `NoGate`/`FixedThreshold`/`M1NoHeadroom`/`M2CalibratedLCB`，含 `uses_candidate_outcome` **可部署性标记**）与 `experiments/analysis/acceptance_replay.py`（冻结数据离线回放，**leave-one-out** 历史避免读到自己的结果）。**16 个新测试**。全量 pytest **903 passed**（基线 887 → +16）。 |
| 2026-09-16 01:28 | 审计方 | ⭐ **回放的真正发现：量化了「在报告集上选」值多少钱。** 按可部署性重排：**可部署** = `M1` +0.0231（相对无门 +0.0012）、`M2` +0.0011（−0.0208，有害）；**不可部署**（必须先在报告集上测一次候选）= `fixed_threshold(0.003)` +0.0293（相对无门 **+0.0074**）。**「在报告集上选」这一项比唯一可部署的真实改进大 6 倍。** ⇒ 这给出了对 EvolveMem `δ=0.003` 固定门的**方法学批评且是我们自己算出来的**：它看起来有效主要来自在报告集上选择，而非决策更聪明。**这比「我们的校准门更好」更强也更诚实**，且不依赖任何我们自己的方法贡献。 |
| 2026-09-16 01:30 | 审计方 | **L3 候选空间（6 个，全部开放）已写入判决表**：C1 验收决策（⚠️ 方法弱、发现有强）／**C2 证据供给（唯一纯输入侧，符合我们的不变量）**／C3 归因（Recuris 有覆盖，需差异化）／C4 日程预算（空白）／C5 跨 campaign 迁移（空白）／C6 纯仪器（四份实证已够撑一篇）。**判决实验优先级 E1 → E2 → E6**（都便宜且共同判决 C6/C2）；**E5 给 MemQ 补 provenance 边建议放弃**（3–4k LOC 换一个方法）；E4 待 E1 结果再评。**「把所有 RSI 方法跑完」的现实含义** = AdaMem + EvolveMem + MemEvolve 的 14 个算子（MemPro 不可能、MemQ 太贵、Recuris 需缺口 D、ALMA/MemCoE/Janus 无标识符）。 |
| 2026-09-16 02:10 | 审计方 | **用户定调：消融先不跑，先实现主表里各方法"自己的"设置。** 输出 `docs/main_table_roster.md`（主表名册与可跑性判决）。**主表结构已核实**：`docs/current_experiment_results.md` 是 `Layer × Method` 表、列按记忆类别×Near/Far、PAST-Bench 26 family；现有 4 行 + **唯一空行 L2 `HermesNative + AdaMem`**。 |
| 2026-09-16 02:12 | 审计方 | ⚠️ **决定性事实：没有一个外部方法原生跑 PAST-Bench**（全部 `[V]`）：MemEvolve=GAIA/xBench/WebWalkerQA；EvolveMem=LoCoMo/MemBench/LongMemEval；MemQ=LLAB/BFCL/LCB/MMMU/ERQA/GPQA；MemPro=LoCoMo；Recuris=τ²-Bench。**⇒ 每个外部方法进主表都要写 PAST-Bench adapter**，这决定所有成本估算。 |
| 2026-09-16 02:15 | 审计方 | ✅ **MemEvolve 与 MemPro 的分水岭已找到 = 是否依赖外部编码 CLI。** MemPro 的编辑/调试循环外包给外部 `codex` 二进制（仓库零实现）→ **不可能**。**MemEvolve 自包含**：`SWEAgentValidator` 直接 `from minisweagent.agents.interactive import InteractiveAgent`（`MemEvolve/validators/swe_agent_validator.py:56`），`minisweagent` **已随仓库 vendored**；`grep shutil.which|codex|claude` 在 `MemEvolve/`+`EvolveLab/` **零命中** → **MemEvolve 可跑**。 |
| 2026-09-16 02:18 | 审计方 | **名册分档**：一档 = 填补唯一的 L2 空行（`HermesNative + AdaMem`，**CLI 已就绪、零 adapter、~5h**）；二档 = MemEvolve（自包含、改规格、14 算子可复用，需实现一个 `BaseMemoryProvider`）或 EvolveMem（adapter 最便宜且有固定门 δ=0.003，但"QA 对 vs 多 episode family"语义跨度是真实风险）；三档 = Recuris（需缺口 D）、MemQ（缺口 B + 3–4k LOC，**放弃**）；不做 = MemPro（更新器不在仓库）、ALMA/MemCoE/Janus（无标识符）。**待拍板：① L0/L1/L2/L3 判定标准（EvolveLab provider 会写记忆，算 L1 还是 L2？）② 是否现在跑 L2 空行 ③ 二档选谁。** |
| 2026-09-16 02:20 | 审计方 | **F1（outcome-only）视图已实现但按用户指示暂停使用**（消融不跑）。改动是**纯增量**：`AdaMemFeedbackView.OUTCOME_ONLY` + allowlist `{terminal_outcome}`；`admem_runtime.build_outcome_only_feedback`（只取 `grading_result` 的 `task_id`+`passed`，**刻意不带 `task_score`/`scores`/`failure_modes`**）；launcher 的 dry_run 分支按视图产出空载荷。**实测验证无泄漏**：F1 载荷不含轨迹、不含分数、不含 grader 内部；F2 不含 outcome；legacy/F3+ 仍 fail-closed。**全量 pytest 903 passed**（F1/F2/runtime/launcher 改动零回归）。**注意：未给 `AdaMemCondition` 加成员**——`admem_experiment.py:110,150` 会遍历该枚举并要求"每个 condition × 每个 replicate"，加成员会打挂既有校验；F 阶梯消融应作为**独立实验轴**而非旧协议的新臂。**另发现两个契约缺陷（记录待修）**：① `adapter_contracts.py` 的 `_FORBIDDEN_FEEDBACK_KEYS` 是**按键名**过滤，`scores`（复数）与裸数字 `0.5` 都能绕过（实测 `{"terminal_outcome": 0.5}` 与 `{"scores": ...}` 均被接受）→ 内容边界可被绕过；② 阶梯定义 `F2 = {terminal_outcome, trajectory}` **包含 outcome**，而我方生产视图 `TRAJECTORY_ONLY` **不含 outcome** → **`trajectory_only` 并不是阶梯上的 F2**，文档中"F2 = 纯轨迹"的表述与契约不一致。 |
| 2026-09-16 03:05 | 审计方 | ⭐ **主表现在可由工具精确复现（goal item 5 的实质进展）。** 新增 `experiments/analysis/main_table.py` + `tests/experiments/test_main_table.py`（7 个测试，把论文表数值冻结为 fixture）。**验证：4 行 × 10 列 = 40 个单元格全部与 `docs/current_experiment_results.md` 逐位一致**（AllMemoryOff / HermesNative / Mem0Static / Mem0+AdaMem）。全量 pytest **910 passed**（903 → +7）。 |
| 2026-09-16 03:08 | 审计方 | ⚠️⚠️ **复现时挖出两个会直接产出错误主表的坑（都已 fail-closed）**：①**聚合文件里现成的 `near.sd`/`far.sd` 字段用的是另一种口径**（跨 family 离散度），**不是**本表文档所述口径（3 个 replicate 均值的 sample SD）——直接读那些字段会得到错一位的 SD（Episodic Near 会得 `±0.0793` 而非 `±0.0065`）。**任何按字面读 artifact 汇总主表的做法都是错的。** ②`outputs/base_memory_formal_20260909/` 里**同一族聚合有两代命名，41 个文件对应 26 个 family**（短 slug `ep01-…` 与长 slug `ep01-prior-case-recall-…` 并存）；裸 `glob` 会把两代**混算**（正是 §3.3 禁止的跨代聚合）。裸 glob 实测 HermesNative 行有 **3 个 group 错**（Semantic 0.8837 vs 0.8818、Proactive 0.6851 vs 0.6888、Overall **0.6449 vs 0.6797**）。已改为按 family slug 精确选取，并把忽略的 **15 个陈旧文件**写进 `ignored_stale_aggregates` 字段。 |
| 2026-09-16 03:10 | 审计方 | **另一个关键事实：任务 ID 命名不规则，距离不能从 ID 解析。** 实测 26 族里存在至少 6 种命名形态（`EP01_I04_eval_near` / `V2_F01_I04` / `FC02_I03b` / `PG01_EVAL_NEAR_1` / `SM01_EVAL_FAR_1` / `SE_FM1_I1`），**且 near/far 的区分方式各不相同**。权威映射只能取 `all_memory_off_result_ledger.json` 的 `transfer_distance`（60 个 evaluation task），已验证它对其余两套来源的 **451 处 task 引用零缺失**（HermesNative 91 + mem0 360）→ 作为 join 键。**规范源在 family config YAML 的 episode `transfer_distance` 字段**。 |
| 2026-09-16 03:12 | 审计方 | 已把复现命令与两个坑写进 `docs/current_experiment_results.md`，并在原表下新增「复现」小节，使该表从**手工维护**转为**工具生成 + fixture 冻结**。**遗留（不影响当前复现）**：那 15 个陈旧聚合文件仍在原地；建议归档而不是删除（保留 provenance），但**需先确认没有别的 reader 在用短 slug 命名**。 |
| 2026-09-16 04:00 | 审计方 | ⛔⛔ **决定性发现：goal item (4)「接入 1 个外部 RSI 方法」在剩余 ~25 天内不可达，建议正式 descope。** 核实运行时接缝后，我此前"实现一个 `BaseMemoryProvider` 即可"的估算是**低估**。**RSIMem 目前唯一的扩展点是一个文本策略钩子**：`benchmarks/past-bench/src/past_bench/runtime/adapters/hermes.py:1080-1081` 的 `agent._rsimem_native_semantic_extraction_prompt = binding.render_review_prompt()`；而 `writer` 被硬校验为 `hermes_native_memory_tool`（`hermes.py:1038-1039`），`semantic_writeback_mode` **只允许** `{"disabled","static"}`（`self_evolve.py:150-151`，另一值已退役）。另实测 **agent 包里没有任何记忆后端抽象**（`grep memory_backend\|MemoryBackend\|memory_provider\|MemoryProvider` over `benchmarks/past-bench/agents/hermes-agent/agent` → **空**）。 |
| 2026-09-16 04:02 | 审计方 | **为什么这致命**：**AdaMem 能被接入，恰恰因为它的"策略"是一段文本**（`render_review_prompt()`），正好落在提示词钩子上。而 **MemEvolve（演化 Python 源码）/ MemQ（Q 值挂记忆条目）/ EvolveMem（42 字段检索配置）/ Recuris（记忆系统规格）全都需要代码/配置级接缝，而该接缝不存在**。接入 MemEvolve 的真实成本 = ①新增 writer 模式 `"provider"` 并改 `self_evolve.py` 校验链 + `hermes.py` 激活逻辑；②宿主侧加钩子把记忆读写路由到 `BaseMemoryProvider`；③MemEvolve 外层生成候选 provider 源码；④**每个候选都要在 PAST-Bench 跑一遍全 agent loop 评测**才能做 Pareto 选择。**⚠️ 且这给出论文的诚实边界：现阶段 RSIMem 只能承载提示词级 RSI 方法。**（按 §3.1.1 不变量，加接缝不违规——加通道 ≠ 限制输出——但那是工程量不是设计问题。） |
| 2026-09-16 04:05 | 审计方 | **真实接缝下的三条路径已写入 `docs/main_table_roster.md` §3.1**：**D1（推荐）descope 外部方法**，论文以 AdaMem + 离线发现为主（成本 0）；D2 让 EvolveMem **独立跑在它自己的 LoCoMo/MemBench** 上做 replication（不进主表，弱但真实的第二数据点；只在 L3 出结果后有余量时才考虑）；D3 新增 provider 接缝（数周，不建议）。**主表唯一确定能加的新行回到 L2 `HermesNative + AdaMem`（5h，零 adapter）。** |
| 2026-09-16 05:10 | 审计方 | ⚠️ **用户纠偏，我此前的 descope 结论撤回。** 用户指出：「接入其他方法的过程刚好可以把两层结构实现起来；其他暂时跑不了是因为我们根本没尝试适配他们；第一层甚至只有两个 component」——**三点全部成立**。我错在把"我们还没造接缝"当成"接不了"。**核实第一层真实状态**（`component_policy.py:296-305`）：`extraction` 可更新（两条路线）；`persistence` mem0-flat 可更新、**hermes-native 只读**（`native_persistence_policy_hook_unavailable`）；**`organization`/`retrieval`/`exposure`/`use` 只有 thin 声明**（`observation_only_policy_hook_unavailable`）；`:178` 明说 "only extraction and persistence have fixed policy contracts" → **原生路线上真正可更新的 component 只有 1 个**。**但四个 thin 的"操作空间"与"证据字段"已经写好**（`_THIN_COMPONENT_OPERATIONS` / `_THIN_EVIDENCE_FIELDS`）→ **接缝是"已画好但没接线"**，提升为可更新 = 契约 + capability 翻转 + 一个运行时 hook。**这不是额外开销，就是框架实现本身。** |
| 2026-09-16 05:15 | 审计方 | ⭐ **由此得到正确的接入映射（`docs/main_table_roster.md` §3.0.1），并发现一个高杠杆点**：**EvolveMem 与 EvolveLab 的 14 个算子需要的是同一对 component —— `retrieval` + `exposure`。做一次，解锁 15 个方法。** 其余映射：AdaMem→extraction（已有）；MemQ→persistence（原生只读）+ 缺口 B provenance 边；Recuris→organization + 缺口 D `CampaignLedger`；MemEvolve→四组件全开 + provider 接缝。**且 `retrieval`/`exposure` 的 hook 比 `extraction` 更容易**——它们是**数据级**的（一个配置 dict、一个选择决策），不像抽取那样要改 agent 行为；EvolveMem 本身就证明了这点（它的整个"架构"是一个 42 字段 config dict）。**接入顺序已改为按解锁面排序**：① 补 L2 空行 ② `retrieval`+`exposure` hook（解锁 15 个）③ persistence+缺口B（MemQ）④ organization+缺口D（Recuris）⑤ MemEvolve。**仍不做**：MemPro（更新器不在仓库）、ALMA/MemCoE/Janus（无标识符）。 |
| 2026-09-16 06:00 | 审计方 | ✅ **用户拍板最终名册与主表结构**：RSI 方法 = **AdaMem / MemQ / Recuris / MemEvolve 四个**；主表 = no memory(1) + native memory(1) + 四个方法(4) + 我们的方法×4(4) = **10 行**。已写入 `docs/main_table_roster.md` §7。旧 mem0 路线的两行（`Mem0Static` / `Mem0+AdaMem`）不在新表内，但冻结数据保留。 |
| 2026-09-16 06:02 | 审计方 | ⚠️ **由 10 行结构强制推出的新架构要求（重要）**：要让 4 个 L3 行存在，**每个方法适配器必须同时暴露两个可替换槽位** —— ①更新算子（挂到某个 component policy）+ ②**验收决策（挂成可替换的 `AcceptanceRule`）**。②是新要求，因为 L3 行 = "同一方法、只换验收决策"，意味着**方法自带的门必须能被摘掉**。各方法自带门与摘除难度：AdaMem **无门** 🟢 / MemQ **无门** 🟢 / Recuris 固定 bootstrap+`reg_cap` 🟡 / MemEvolve 无阈值配对比较 + 固定判据冒烟门 🟠（两处都要换）。**必须在适配时就设计成可摘，不能事后再拆——否则 L3 行做不出来。** |
| 2026-09-16 06:05 | 审计方 | **成本分布（诚实提示）**：AdaMem 🟢 0（已通）／MemQ 🟡 中（`persistence` policy + 缺口 B provenance 边）／Recuris 🟡 中（`organization` hook + 缺口 D `CampaignLedger`）／**MemEvolve 🔴 大**——它是唯一形状不同的：演化**代码**，需要"生成候选 → 评测候选 → 选择"的外层循环 + provider 接缝 + 四组件全开，而其余三个只需把更新算子插进一个 component 槽位。**建议前三个作为承诺集（8 行），MemEvolve 作为 reach 目标（凑满 10 行）。** |
| 2026-09-16 06:40 | 审计方 | ✅ **用户定案：暂缓 MemEvolve，承诺前三个（AdaMem / MemQ / Recuris），并要一份两轨清单。** 产出 **`docs/execution_checklist_20260916.md`**（当前计划，权威）：**轨 A = 跑 AdaMem**（A0 前置→A1 冻结 manifest→A2 物化+闸门校验→A3 正式跑 ~5h→A4 契约校验→A5 聚合→A6 填主表，每步带命令与判据）；**轨 B = 架构完善**（B1 把 4 个 thin component 提升为可更新，**B1.1+B1.2 retrieval+exposure 优先**因为一次解锁 15 个方法；B2 layer 2 五个契约；B3 词汇表统一；B4 三个方法适配器）。**主表目标改为 8 行**（MemEvolve 暂缓后）。已在 `docs/implementation_handoff_checklist.md` 顶部加取代声明，明确其 §2/§3/§4/§5/§7.1 **仍然有效**，被取代的只是 §6/§7.3/§8。 |
| 2026-09-16 06:45 | 审计方 | **清单中明确了几条硬约束供执行方遵守**：①输入侧收窄不干预输出（§3.1.1），且**新增 component hook 不违规**（加通道 ≠ 限制输出）；②两代 artifact 不得混算（已知两处：`trajectory_only` vs `full_trajectory`；`outputs/base_memory_formal_20260909/` 的 41 文件对 26 family 两代聚合）；③不得改变 `request_digest`；④**每个适配器必须暴露两个可替换槽位**且门的可摘性**必须在适配时设计**；⑤验收 = 全量 pytest（**当前 910 passed**）+ `compileall` + `git diff --check`。另在排期里写了关键提醒：**瓶颈是写作不是算力**（历史同类跑 4.3h），第 4 周才动笔太晚 → 建议第 1 周起就把实证写成论文素材。 |
| 2026-09-16 06:48 | 审计方 | **轨 A 的一个执行风险已写入清单**：manifest 会记录 `code_revision`，聚合会强制它一致，因此**跑动中不得修改 `experiments/adamem/*` 或 `src/rsimem/**`**（并发 Agent 改代码会导致各 batch revision 不一致 → 聚合 fail-closed）。当前工作树为 `dirty`，可跑但不适合作为论文冻结 revision，A0 要求先与主线确认没有在途的实验代码改动。**中断是安全的**：已有 accepted `batch_result.json` 的 batch 会被跳过。 |
| 2026-09-16 07:20 | 审计方 | ✅ **轨 A 的 A1+A2 已在真实 26-family manifest 上跑通（provider-free）。** A1 冻结 manifest：digest `89e0be8f…`，26 family / 2 条件 / 3 replicate，revision `06835ad`（**dirty**）；`audit-manifest` accepted。A2 物化：**156 identities，8.7 秒**；`verify` 返回 **`accepted: true`、`gated_b2_run_count: 0`、`declared_metadata_abstentions: 0`**（与旧世代的 `78 gated / 57 abstentions` 形成双向对照）。产物 `outputs/hermes_native_adamem_formal_20260916_06835ad_preflight/`（8.0MB，`outputs/` 已在 `.gitignore:194`）。**⚠️ 这是 preflight 不是正式 run**——冻结时工作树 dirty，不构成可引用 revision；**正式 A1 必须在代码冻结后重做**。A0 已核实：最近 2 小时改动全是我自己的，主线未在途改实验代码。 |
| 2026-09-16 07:25 | 审计方 | ⚠️ **执行中挖出一个 provenance 缺陷：revision 校验是循环的。** 链路：`formal_manifest.code_revision` → `run_formal_suite` → `run_replicate_batch(code_revision=...)`（`replicate_batch.py:64` 是**入参而非计算值**）→ `run_manifest.json`；聚合 `_run_record` 只比较 `run_manifest["code_revision"] != formal_manifest["code_revision"]`——**拿 manifest 与它自己传下去的值比，从不与实时 git 状态比**。后果：**dirty tree 与跑动中改代码都检测不到**；我们声称的 fail-closed provenance 在这条边上**是信任而非校验**。**建议修法（不破坏冻结 artifact）**：**新增** `observed_code_revision`，在 batch 启动时实时读 git 写入，聚合校验它、保留 `code_revision` 为"声明值"，不一致即判 provenance 失败。**归属**：`experiments/adamem/*` + `experiments/replicate_batch.py` 属主线区域，动前须登记。已写入 `docs/execution_checklist_20260916.md` §A0.1。 |
| 2026-09-16 07:50 | 审计方 | ⚠️ **用户反馈：清单里看不到"具体要做的内容"在哪。** 两个原因，都已修：①**文档太多（8 份）分不清权威**——已在 `docs/execution_checklist_20260916.md` 顶部加**文档地图**，逐份标明权威范围；②**Track B 只写了"补哪个 component"，没写"具体补什么"**——已补 **§B1.1/B1.2 可实现级规格**。 |
| 2026-09-16 07:55 | 审计方 | ⭐ **B1.1/B1.2 规格的关键发现：retrieval/exposure 的接缝在 `src/rsimem/hosts/hermes/hermes_integration.py`，且证据钩子已存在、只缺 policy 钩子**（正好对应 thin 声明的 `policy_hook=False, evidence_hook=True`）。现状：`_native_semantic`(`:272`) **全量注入无 top-k**；`_native_episodic`(`:285`) 有真检索（SQLite FTS5 + `bm25()`，`ORDER BY rank_score` `:300`）；procedural(`:1010-1070`) 有 `all_ids`→`selected`。三处**都已发 `candidate_artifact_ids`/`selected_artifact_ids` 证据**，与 `_THIN_EVIDENCE_FIELDS[RETRIEVAL]` 一致。**⚠️ 另发现当前缺的一环：`ComponentPolicy` 只有 `allowed_operations`，没有参数载荷**（extraction 的策略体在 `hermes_adamem_policy.py` 的提示词里）→ retrieval/exposure 需要各自的**内容安全参数体**（`RetrievalPolicyBody` / `ExposurePolicyBody`）。 |
| 2026-09-16 07:58 | 审计方 | ⭐ **并发现 EvolveMem 的 42 字段 θ 正好映射到这两个 component**：`k_sem/k_kw/k_str`→`retrieval.QUERY` 的 top-k；`fusion`+`{w_v}`→`retrieval.ROUTE`；`max_context`/`B_ctx`→`exposure.SELECT` 的注入预算；`answer_style`/verification→`exposure.RENDER`。**⇒ 这两个 hook 做完，EvolveMem 只差"把 θ 序列化成一个 policy artifact"，且同时解锁 EvolveLab 的 14 个算子。** 规格已含 5 组测试要求（动作空间 reject / content-safe reject / 钩子真生效 / **无 policy 时 == 现状的回归保护** / capability 翻转）。 |
| 2026-09-16 08:20 | 审计方 | ⚠️ **用户指出：我一直没「派单」。确实如此** —— 此前只在本文件追加 Log、并写了多份计划文档，但**协议里没有派单节，另一个 Agent 不会自动去读审计方的计划文档**。已在本文件**顶部新增 §0 派单**（审计方 → 主线），这是当前唯一的待办清单：**W0** 提交当前工作区（W1 的前置，因为 manifest 需干净 revision）/ **W1** 跑 AdaMem（轨 A，产出主表 L2 行，含 CLI 入口与全部注意事项）/ **W2** `retrieval`+`exposure` policy hook（轨 B，解锁面最大：EvolveMem + EvolveLab 14 算子）/ **W3（可选）** 修循环 revision 校验。每条都给了「参考文档 / 涉及文件 / 验收判据 / 注意」，并附「明确不做」与「不可违反」。 |
| 2026-09-16 08:22 | 审计方 | **派单的分工依据**：W1/W2/W3 全部落在**主线的活动区**（`experiments/adamem/*`、`src/rsimem/hosts/hermes/*`、`src/rsimem/memory/component_*.py`、`experiments/replicate_batch.py`），所以派给主线是正确的，审计方不改这些文件。**顺序理由**：W0 先提交 → W1 的 manifest 才记录到干净 revision，其数值才能进论文；W2 会改 `hermes_integration.py`，若先做则 W1 的 revision 立刻被取代，所以 W1 排在 W2 前。（W2 的规格已含"无 policy 时 == 现状"的回归保护，所以二者语义上不冲突，只是 revision 稳定性考虑。） |
| 2026-09-16 08:30 | 主线实验方 | **W0 完成**：将当前 CLI、campaign、analysis、AdaMem trajectory 边界、文档和测试冻结为 `a10e95a`。提交前全量测试 **`910 passed in 126.59s`**，`python -m compileall -q src experiments` 与 `git diff --check` 均通过；提交后 `git status --porcelain=v1` 为空。下一步按 W1 用该 clean revision 重新冻结 AdaMem formal manifest。 |
| 2026-09-16 10:30 | 审计方 | ⚠️⚠️ **PAST-Bench 原生协议审计完成（3 个子代理 + 自查），发现我们的主实验协议与基准有根本性偏离。派单已重写（§0 修订版）。** 三个环节全断：①launcher 硬编码 `--persistence-variant with_persistence`（`admem_launcher.py:195`）与 `--compare-no-persistence` **硬冲突**（`cli.py:2209-2214` SystemExit）；②因此我们的 run **没有 `sequence_comparison.json`**（实测只有 results+summary）；③`past-bench v2-report` **要求**它，否则 `cli.py:3517-3519` SystemExit。**⇒ 主表每个数字都是我们自己的度量；基准头号指标 `FamilyEvolveScore` 在我们的设计上是 `None`**（需要 `without_persistence` 变体）。 |
| 2026-09-16 10:35 | 审计方 | ⚠️ **并发现一个会让配对实验第一轮就崩的冲突（W1b）**：`runner/self_evolve.py:172-184` 在 `persistence_enabled=False` 且设了 AdaMem 策略时**直接 raise**（"Hermes-native AdaMem policy requires native semantic memory"）；而策略设在 `sequence.hermes` 上（`cli.py:2111`），**两个变体共享同一 sequence 对象** → without 变体必然命中。修法建议：变体循环里 `persistence_enabled=False` 时清空该字段。 |
| 2026-09-16 10:40 | 审计方 | **三个必须知道的基准怪癖（已写入派单）**：①**PG01–06 被静默排除**在头号指标外（无 baseline bucket，`runner:2491-2499`）→ 基准头号数只覆盖 **20/26 族**；②**shipped config 陈旧**：从 `family.yaml` 重生成得 215 episode（control 82），shipped 是 204（control 71）——10 个族声明了未 ship 的 `C04_control_wrong_mechanism`；③**`reflection` 有两种含义**：runner 生成的遥测反思**不打分**（`task_score` 硬编码 0.0，`runner:2094-2097`）vs manifest 声明为 `bucket: reflection` 的**真任务正常打分**。 |
| 2026-09-16 10:45 | 审计方 | ⭐ **两条对我们有利的发现**：①**`--reflection-off` 就是基准自带的反馈通道消融**（`cli.py:3703` help 原文 "§15 reflection_off control: disable Hermes reflection on this run"），精确关掉"每轮反思并持久化进同一记忆库"（`cli.py:3231`）→ **零成本，直接支撑卖点 A**，已列为 W3。②**Hermes+ 的 `gate` 是关键词规则+硬编码重试上限 1，`grep -i calibrat` 在 `evolve_controller.py` 零命中**（`evolve_controller.py:487-504` + `run_agent.py:6104,7467`）→ **基准自己的参考方法就是"验收门不校准"的最权威实例**，直接支撑卖点 B。 |
| 2026-09-16 10:50 | 审计方 | **用户拍板：重跑无所谓（本来就还没开始跑），要求按基准对齐并重新派单。** 已重写 §0 派单为 **W0 提交 → W1 改配对协议（含 W1b 冲突修复）→ W2 跑配对主实验（成本 ×2，约 17–20h）→ W3 `--reflection-off` 消融（零成本）→ W4 报告层对齐（读 `v2_ability_report.json`、列名改四个 ability、标注旧四组为 legacy）→ W5 可选清理**。**另明确 ⛔ 不做"多轮迭代测量"**：`teach_rounds` 只在 `single_task` 模式，而 26 族全是 `episodes` 模式，且 `single_task` 不建 persistence backend 无法配对——**基准没有为 26 族提供多轮测量**（用户此前的直觉正确，但基准自己做不到）。 |
| 2026-09-16 11:30 | 审计方 | ✅ **W1b 已由审计方修复并验证（`benchmarks/past-bench/` 不在 do-not-touch 清单，故可直接改）。** **实证**：`build_hermes_extra_body(persistence_enabled=False, policy=…)` → `ValueError: Hermes-native AdaMem policy requires native semantic memory`（`runner/self_evolve.py:172-184`）；而策略设在共享的 `sequence` 对象上（`cli.py:2111`）→ `without_persistence` 变体必然崩，配对实验会**在第一轮就失败**。**修法**：episodes 变体循环顶部保存原值、按 `persistence_enabled` 决定是否携带策略——**不削弱校验**（真误配仍 fail-closed），只决定哪个变体带策略。**已文档化**于 `benchmarks/past-bench/RSIMEM_MODIFICATIONS.md`（benchmark 改动必须披露）。**回归测试** `tests/hosts/test_paired_protocol_policy_scoping.py`（3 个，含 CLI 源码守卫）。**新增 W1c（主线）**：正式跑之前必须做**单族配对 smoke run**（5–10 分钟），因为**我们从未跑过配对协议**——判据是产出 `sequence_comparison.json` 且无两个已知报错。 |
| 2026-09-16 12:00 | 主线实验方 | **W0（修订协议）完成**：已终止旧 `--persistence-variant with_persistence` provider 作业，既有 `outputs/hermes_native_adamem_formal_20260916_eacb09d/` 保留为旧协议 provenance，不参与新协议聚合。冻结审计方的 W1b 策略作用域修复、回归测试和修订版派单；全量回归 **`913 passed in 132.53s`**，W1b focused **`3 passed`**，`compileall` 与 `git diff --check` 均通过。下一步执行 W1a：launcher 改用 `--compare-no-persistence`，然后做单族配对 smoke 与 `v2-report` 验收。 |
| 2026-09-16 约 16:00 | 主线实验方 | **W1 完成**：W1a 将 `experiments/adamem/adamem_launcher.py` 改为只传 `--compare-no-persistence`，并加 launcher 协议断言；W1b 进一步覆盖 shared-cold pre-pass，确保无持久化路径不会携带 Hermes-native AdaMem policy。focused **`19 passed`**，全量 **`913 passed in 132.77s`**，`compileall` / `git diff --check` 通过。真实 provider 单族 SM01 最小配对 smoke（仅 cold+learn，明确标记为 protocol-only）生成了 `with_persistence/`、`without_persistence/`、`sequence_comparison.json`；artifact audit 确认 policy 只存在于 with 变体；`past-bench v2-report` 成功生成 family/ability/benchmark/task/markdown 报告。完整 8-episode SM01 尝试因 provider 延迟在运行时限内未完成，不作为验收或结果；旧协议和失败 attempts 均保留 provenance。下一步可冻结新 manifest，进入 W2。 |
| 2026-09-16 晚 | 主线实验方 | **W2 已启动**：基于 clean worktree `1fe7ec8`（分离路径 `/mnt/20t/xubuqiang/Study/RSIMem-w2-v3`）重新冻结 manifest，digest `94ea309b…`，26 family × 3 replicate × 2 condition，共 156 identities；provider-free materialize 与 verify 均 accepted（156 runs、B2 gated=0、metadata abstentions=0）。首次 provider attempt 使用同一 manifest 但因历史遗留 `notes` 服务占用端口并造成 infra-blocked，已停止且保留为 provenance；清理了旧 agent 容器和 19 天前遗留服务。当前正式作业在 tmux `rsimem-w2-1fe7ec-r2`，新 root `outputs/hermes_native_adamem_formal_20260916_1fe7ec8_r2/`，只加载配对协议代码，API key 不写入日志。 |
| 2026-09-16 12:40 | 审计方 | ✅ **用户拍板多轮协议：给 outcome（提到真 F2）+ 每轮都评测（要改善曲线）。** 产出 **`docs/round_loop_protocol.md`**（我们自己的扩展，含"必须声明"的边界），并新增派单 **W6**。**依据**：Recuris 的诊断器输入含 `matrix`(outcome)+`trajectories`+`failure_details`+`fingerprint`（`Recuris/.../downstream.py:186`）→ **我们此前只给轨迹不给 outcome，比领域所有方法都严苛，无法同边界比较**。**协议**：`for k in 1..N: prefix 在 policy_{k-1} 下跑 → update(parent=policy_{k-1}) → policy_k → suffix 在 policy_k 下跑 → s_k`。**不变式**：更新器只读 prefix（`admem_launcher.py:389`）⇒ eval 永不喂回 ⇒ 各轮共用同一 held-out cohort，**无泄漏**。**改动**4 处 + 循环（`policy_root` 硬编码、`policy_active.json` 已写无人读）。**每轮落盘 = `CampaignLedger`**（用户指出"layer 2 因此承重"）。成本 N×（N=3→3×，且该臂不需配对）。 |
| 2026-09-16 12:45 | 审计方 | ⚠️⚠️ **同时发现一个必须处理的定位风险：Recuris 的 `gates.py` 已经实现了我们为 layer 2 设计的全部四个契约。** 其模块 docstring 原文：*"The deterministic discipline layer: four gates, all of them code. Nothing here consults a model… A model proposes; whether the proposal is kept is decided by arithmetic over **held-out outcomes**. That asymmetry is **the load-bearing part** of the whole system."* 四门 = ①**`held_out_paired_gate`**（配对显著性 + `reg_cap`，**唯一准入闸门**）／②**`leakage_check`**（禁测试集答案）／③**`fingerprint_verify`**（机制必须真触发过）／④**`Ledger`**（do-not-repeat）。**⇒ 逐条对应我们的 `AcceptanceRule` / content-safe 边界 / `mechanism_fired` 校验 / `CampaignLedger`（缺口 D）。** §4.1 早已承认 gates/fingerprint/attribution 被覆盖，**但"连 Ledger 也有"是新的**。**处置已写入 `round_loop_protocol.md` §7**：layer 2 定位收窄为"**方法无关 + 与基准指标可对齐**"（`gates.py` 是 Recuris 内部私有的：`Verdict`/`Ledger`/fingerprint 名字都不通用）；而**多轮 (b) 迭代协议才是真正没有先例可对标的**（Recuris 的 4 轮是"跑→诊断→打补丁→held-out 验证"，不是"评测集每轮重复测量得改善曲线"）。 |
| 2026-09-16 13:40 | 审计方 | ⚠️ **用户发现轮次循环的一个漏洞，验证后确认为真：第二轮 update 看不到第一轮的更新过程。** 实证：`build_feedback_request`（`admem_adapter.py:279`）的请求**只有** `policy`（当前策略）+ `feedback`（本轮 prefix）。所以第二轮**看得到状态、看不到过程**——不知道上一轮改了什么、为什么改、改完是变好还是变坏、哪些改动已试过失败。`grep lesson|changelog|prior_attempt` 在本仓库仍零命中。**⇒ 这正是 `缺口 D`（`CampaignLedger`），而且 Recuris 的 `gates.py` 第 4 道门就是 `Ledger`（"the do-not-repeat record"）——是领域标配不是加分项。** |
| 2026-09-16 13:45 | 审计方 | ⭐⭐ **用户由此给出一个干净的定义（已写入 `round_loop_protocol.md` §9）：**「不然我们这里不能叫做 RSI 了，只能说是重复多次的 self-improve」⇒ **一次自我改进 = 产物变好、算子不变；递归自我改进（RSI）= 算子因为看到自己的历史而变好。判据只有一条：更新器的输入里有没有它自己的更新历史。** **⇒ 新增正交于 F 阶梯的 L 轴**：`L0` 无更新过程记忆（= 重复的 self-improve）／`L1` 有历次 `(改动, 结果分, 决策)`（= RSI）／`L2` + 未采纳候选的反事实估计（暂不做）。**定义 `RSI ⟺ L≥1`。** L 是**层 2 的通道**，不在 F0–F5 内，必须走 `InformationRequirement` 声明（否则信息闭合审计 fail-closed）——**这把我们自己设计的两个契约对上了**（缺口 D 在输入侧的正式位置）。 |
| 2026-09-16 13:48 | 审计方 | **依据 `[V]` + 一个论文级的观察**：**Recuris 是 L1**（`gates.py` 的 `Ledger`）；**PAST-Bench 不适用 L，甚至按此定义不是 RSI**——它的 agent **从不改自己**（`grep self-modif|rewrite.*agent|evolve.*architecture` 在 `src/` 零命中），标题里的 "Recursive Self-Improvement" 实际只是 (a) 经验累积。**⇒ 论文可以主张：我们给出定义，指出领域（含基准标题）把"重复的 self-improve"叫做 RSI，并首次测量二者的差别。这比"验收校准"强得多。** **新增消融（没人做过）**：同一轮次循环跑 **L0 vs L1**——闭环到底有没有用。**顺序已改**：`CampaignLedger` → W6(L0) → W6+L1 消融。 |
| 2026-09-16 15:10 | 审计方 | ⚠️ **用户纠偏（重要）：我把故事转成了批判型，错了。** 用户原话：「我们的故事并不是『领域把重复的自我改进叫做 RSI，我们指出这个混淆』。我们要做的是**从信息论的角度去看什么样的信息对于递归自我改进是必要的**，我们一直都是这个故事，而不是说你看到了他们评估有一点问题，就把故事转向批判整个领域。」**已重写 `docs/story_and_code_realignment.md` 为 v2**：一句话故事改为「**从信息论的角度：一个记忆系统要能递归地自我改进，至少需要看到什么信息？**」；那些批判（0/8 无消融、EvolveMem 在报告集上选、全领域不记账）**全部降级为"动机"**，不再是论点。 |
| 2026-09-16 15:15 | 审计方 | ⭐ **用户第二条纠偏（让设计更对了）：通道不一定要阶梯状，可以并行选。** 原话：「**我们也不一定是做阶梯状的，我觉得其实就并行选，而不是一定要阶梯状，不一定要定死**」。**⇒ 设计原语从"嵌套阶梯"改为"通道清单 + 任意子集"**，`F0–F5` 降为**命名便利**。三条理由：①嵌套**强制冗余**（要测 MemQ 的 provenance，按阶梯就必须同时给 outcome+trajectory+canonical_events）；②嵌套**混淆归因**（A 比 B 多三档时说不清是哪一档起作用）；③**基准自己就是 add-one / leave-one-out**（`run_hermes_plus_mechanisms_full.sh` 与 `..._full_minus_one.sh`），不是爬梯子。**消融方式改为 add-one + leave-one-out。代码影响**：`benchmarks/past/adapter_contracts.py` 的 `_FEEDBACK_ALLOWLIST`（现为 6 个固定命名集）需放宽为允许**显式任意子集**。 |
| 2026-09-16 15:18 | 审计方 | **用户第一条纠偏的另一半：阶梯/通道首先是"让三个 baseline 能跑"的集成契约。** 原话：「我们这里阶梯消融其实也是为了能够先跑起来那三个 baseline，比如说 memq, recuris, adamem 设置的」。核实：三个方法**要的通道完全不同** —— AdaMem 需 trajectory(+outcome)；**MemQ 需 `provenance_joins`**（缺则 `compute_bellman_td_and_accumulate` 静默产零边）；**Recuris 需 `update_process_memory`(L1)**（其 `gates.py` 第 4 道门就是 `Ledger`）。**⇒ 没有统一的"声明所需通道 + 缺料 fail-closed"，三个方法各带一套输入，不可比。** 这正好接上我此前设计的 `InformationRequirement.required_channels`（本来就该是任意子集）。 |
| 2026-09-16 15:20 | 审计方 | **代码盘点按正确判据重做（判据：它是仪器 / 基准 / 被测方法吗？三者都不是才删）。** ①**仪器**（F 阶梯/通道定义、**`native+ledger` 台账与桥**、信息闭合审计、`AcceptanceRule`）→ **留，这是贡献本身**；②**基准自己的** → 留 + 改用；③**被测方法**（AdaMem 策略）→ 留；④**我们发明的、与通道无关的**（旧四组分类及其聚合脚本、mem0 路线 6 个实验模块）→ **删/重写**；⑤**冗余实现**（mem0-flat 记忆实现）→ 退役。**⚠️ 明确撤回 v1 的"46k 行取舍"一节**：`native+ledger` 是仪器，删了通道就无法控制，而"控制信息"是我们唯一要做的事。**另新增一条必须做的前提验证（§8.2）**：`native` vs `native+ledger` 同族跑分应**相同**——不同则说明插桩扰动了行为，我们所有"观测不扰动"的主张会塌。 |
| 2026-09-16 16:00 | 审计方 | ✅ **用户确认故事，并要求更新 checklist → 派单已改为 v3（`docs/agent_coordination.md` §0）。** 结构从「对齐基准」变为「**信息必要性**」：**阶段 1** 主结果（W0 ✅ / W1 进行中 / W2–W4，主线）/ **阶段 2** 把通道变成可控的（**W7 通道集合泛化** + **W8 插桩对照**，审计方，与阶段 1 并行）/ **阶段 3** **W9 必要性矩阵（add-one / leave-one-out，论文核心，需 provider）** / **阶段 4** W10 L 轴 D2（审计方，独立轨）/ **阶段 5** W5 清理。**W6（在 PAST-Bench 上自造轮次循环）标记为「已被 W10 取代」**（若 D2 走通即不需要）。**W0–W4 编号与内容不变**（主线正在做，不重排）。 |
| 2026-09-16 16:05 | 审计方 | **新增四项的具体内容（W7–W10）**：**W7 通道集合泛化** —— `_FEEDBACK_ALLOWLIST` 现为 **6 个固定命名集且嵌套**，而设计原语是**任意子集**；**没有这个改动，add-one/leave-one-out 矩阵摆不出来**。涉及 `benchmarks/past/adapter_contracts.py` + `mem0_flat/adamem_adapter.py` + `adamem_runtime.py`；验收含「任意子集可构造（如 `{terminal_outcome, provenance_joins}` 跳过 trajectory）」「F0–F5 向后兼容」「缺料 fail-closed」。**W8 插桩对照** —— `native` vs `native+ledger` 同族跑分**必须相同**；不同则说明插桩扰动行为，我们所有"观测不扰动"主张要重审（2 个族级 run，便宜）。**W9 必要性矩阵** —— add-one + leave-one-out，产出四条结论（必要且不可替代／可替代／**协同**／**冗余**）；**预期 MemQ 去掉 `provenance_joins` 崩、Recuris 去掉 `update_process_memory` 崩、AdaMem 是发现不预设**。**W10 L 轴 D2** —— 三步（零 LLM 可行性 → 连通 → L0/L1 消融），**不阻塞阶段 1–3**。**分工**：W7/W8/W10 审计方；W1–W5/W9 主线（需 provider）。 |
| 2026-09-16 17:30 | 审计方 | ✅ **W7a 完成（通道集合泛化，`src/rsimem/benchmarks/past/adapter_contracts.py`）。** 三处改动：①`FeedbackCondition` 增 `CUSTOM`；②新增 **`FEEDBACK_CHANNELS`**（7 个合法通道，含 `update_process_memory` 与 `resource_telemetry` 两条**刻意不在任何命名档内**的通道）；③`FeedbackView` 增 `channels` 字段 + `channel_set`/`channel_digest` 属性。**关键替换**：`propose_update` 的信息闭合检查从** `list(FeedbackCondition).index(...)` 的阶梯下标比较**改为 **`channel_starving` 的集合包含**——在阶梯上行为完全一致，但能表达任意子集。**新增 `required_channel_set` / `channel_starvation` / `named_feedback_channels` 三个纯函数。** |
| 2026-09-16 17:35 | 审计方 | ⭐ **并修掉一个会制造假结论的不对称**：`MethodCapabilities.required_feedback` 原来只接受**命名档**。后果——**MemQ 只需 `{terminal_outcome, provenance_joins}`，但被迫声明 F4（额外带上 trajectory + canonical_events）⇒ leave-one-out 去掉 trajectory 会误判"trajectory 必需"**。已放开为**同时接受命名档与裸通道名**（`_declaration_token`），`payload()` 改为直接发字符串（对既有命名档输出**不变**，无破坏）。**实测对照**：裸通道声明下"去掉 trajectory"→✅接受、"去掉 provenance"→缺 provenance_joins；若按 F4 声明则"去掉 trajectory"→误判缺 trajectory。**这就是本次改动存在的理由。** |
| 2026-09-16 17:40 | 审计方 | **W7a 验收**：新增 `tests/core/test_feedback_channels.py`（**11 个测试**）：命名档不变（向后兼容）／阶梯非原语（两条新通道在所有命名档之外）／任意子集可表达（provenance 不带 trajectory）／`CUSTOM` 与 `channels` 必须配对／未知通道 reject／values 仍须在所选通道内／闭合判定是集合包含而非下标／**裸通道避开假必要性**（回归）／混合声明／**`value_digest` 钉死为 `332773260991469f…`（冻结产物保护）**／`channel_digest` 与 `value_digest` 分离。`tests/core/test_adapter_contracts.py` 8 passed 向后兼容。**全量 pytest 913 passed。** |
| 2026-09-16 23:15 | 审计方 | ⚠️⚠️ **发现并实测确认一个会让 worktree 隔离失效的 venv 混装（请主线优先处理，涉及 W2 开发循环是否真的生效）。** 事实：`RSIMem/.venv` 的三个 editable 安装**指向不一致** —— `rsimem` → `RSIMem/src/rsimem`（finder mtime 09-11）、`past_bench` → `RSIMem/benchmarks/past-bench/src`（pth mtime 08-29）、**`hermes_agent` → `RSIMem-w2-v3/benchmarks/past-bench/agents/hermes-agent`（finder mtime 09-15 23:06）**；worktree `RSIMem-w2-v3` 于 09-15 23:04 从 `1fe7ec8` detached 建立（`git worktree list` 确认）。**实测（cwd = `RSIMem-w2-v3`，用 `RSIMem/.venv/bin/python`）**：`rsimem`→RSIMem、`past_bench`→RSIMem、`experiments`→**w2-v3**、`run_agent`→w2-v3。**⇒ 后果**：①2026-09-15 21:25 的 Log 说"在独立 worktree `RSIMem-w2` 开始 W2，避免修改 formal run 所在 worktree"，但 W2 的核心改动（`src/rsimem/hosts/hermes/hermes_integration.py`、`component_*.py`）**属于 `rsimem` 包，在 worktree 里改完不会被 import**（meta_path 里 `PathFinder` 排在 `_EditableFinder` 之前，而 `rsimem` 不在 worktree 根，只存在于 `src/` 下）→ **编辑静默不生效**，测出来的还是主工作区的代码，可能得到"改了没效果 / 没改也一样"的假结论。②反过来，审计方在主工作区改 `src/rsimem/**`（W7b 等）会被对方的 worktree 运行 import 到，隔离是双向失效的。③副作用：`tests/core/test_baseline.py::test_matching_baseline_identity_passes` 变红（全量 **923 passed / 1 failed**，唯一失败就是它，见 `baseline.py:243-252` 的 `editableHermesPath == "benchmarks/past-bench/agents/hermes-agent"` 断言）。 |
| 2026-09-16 23:17 | 审计方 | **建议的修法（零安装，比再建 venv 便宜，且比现在更隔离）：worktree 里一律用 `PYTHONPATH` 前缀。** 已实测：`PYTHONPATH=<wt>/src:<wt>/benchmarks/past-bench/src:<wt>/benchmarks/past-bench/agents/hermes-agent` 时 `rsimem`/`past_bench`/`run_agent` **三者全部解析到 `<wt>`**（PYTHONPATH 目录由 `PathFinder` 扫描，而 `PathFinder` 排在两个 `_EditableFinder` 之前 ⇒ 覆盖生效）。**审计方的处置：不擅自改共享 venv**（那是主线的开发资源，且改动会立刻影响对方正在进行的 W2），只登记；请主线自行选择：(a) worktree 用 PYTHONPATH（推荐，无需重装）/ (b) 在 worktree 内建独立 venv（`RSIMem-w2-v3/.venv` 现为空目录，看起来本就是为此准备的），并把共享 venv 的 `hermes_agent` **指回 `RSIMem`** 以恢复主工作区一致性。**在这件事解决前，双方对"全量 pytest 绿"的引用都要扣掉这 1 个环境性失败**（已证明与代码改动无关：该断言只读 `importlib.util.find_spec("run_agent").origin` 与 manifest 的 `editableHermesPath`（`baseline.py:243-252`），实测 origin 已是 `RSIMem-w2-v3/...`，属 venv 状态）。 |
| 2026-09-16 23:55 | 审计方 | ✅ **W7b 完成（AdaMem 侧接受任意通道子集），W7 全部做完，已提交 `9c00779`。** 三处：①`adamem_adapter.py` 新增 `resolve_feedback_channels`（视图→通道集合）与 `adamem_channel_fields`（通道集合→载荷字段），`AdaMemFeedbackView` 增 `CUSTOM`；`build_feedback_request`/`update_policy` 增可选 `channels`。**命名视图的字段集合逐字不变 ⇒ `request_digest` 不变**（新增两个 `request_digest` 冻结钉子：`trajectory_only`=`278d246e…`、`outcome_only`=`f1156091…`，见 `test_adamem_feedback_channels.py`）。②`admem_runtime.build_pure_process_feedback` 改为**只产出被请求的通道**；空集合 = 合法的"无反馈"臂；`terminal_outcome` 仍要求至少一个已评分 episode。③**两类失败刻意区分**：设计里不存在的通道 → `unsupported feedback channel`（编程错误）；设计合法但本适配器无生产者（如 `provenance_joins`）→ `AdaMem cannot supply feedback channel(s)`（**信息饥饿，必须报错而非静默降级**）。这正是 `layer2_architecture.md` §3 那条 fail-closed 原则在方法侧的落地。 |
| 2026-09-16 23:57 | 审计方 | **⚠️ 披露一处越界改动（我改了主线的文件，理由与影响如下）**：`experiments/adamem/adamem_launcher.py` 的 **dry-run** 分支原本按 `feedback_view is OUTCOME_ONLY` 二选一硬编码空载荷，`CUSTOM` 一旦生效就会拿到**错误形状**（一个没要 trajectory 通道的臂会收到 trajectory 字段）。已改为**从解析出的通道集合推导**空载荷。**对既有两个命名视图输出逐字不变**（`trajectory_only`→`{messages,tool_calls,visible_output}`、`outcome_only`→`{terminal_outcome}`），因此不影响 materialization；同时删掉了因此不再使用的 `AdaMemFeedbackView` 导入。**未加 `--feedback-channels` 参数、未改 `run_manifest`/receipt 的 `feedback_view` 字段**——见下面 W7c。 |
| 2026-09-16 24:00 | 审计方 | **新增 W7c（必需，是 W9 能否开机的前提）**：现在通道子集在**库层**可表达（W7 验收已满足），但**还没有任何启动路径能把一个子集带进一次真实 run**，而且**子集没有进入 provenance**——run 里只会记 `feedback_view: "custom"`，**看不出这一臂到底给了哪些通道**，W9 的 add-one/leave-one-out 表就无法从 artifact 反查。W7c 要一次做完（半做会产出不可诊断的 provenance）：①launcher 加 `--feedback-channels <csv>`（**默认空 = 现行为**，保证既有 `request_digest` 与 materialization 不变）；②`AdaMemUpdateResult`/`AdaMemPolicyReceipt`/`run_manifest.json`/`feedback_request.json` 增**通道集合**字段（`AdaMemUpdateResult` 在 `adamem_adapter.py`，其余在 `admem_runtime.py`/`admem_launcher.py`，均在 W7 授权面内）；③`adamem_validation_audit.py` 的 `feedback_view == "trajectory_only"` 硬断言改为**按声明的通道集合校验**（否则新臂会被审计拒绝）；④矩阵驱动脚本（add-one：从空集逐个加；leave-one-out：从满配逐个减）。**验收**：默认路径 byte-identical、任一子集可在 artifact 里反查、缺料 fail-closed。 |
| 2026-09-16 24:02 | 审计方 | ✅ **工作树已回到 clean（`9c00779`）⇒ 主线现在可以冻结 clean-revision manifest 进入 W2。** 本次提交顺带恢复了另一件事：`docs/agent_coordination.md` 的 v3 派单改写与我此前多轮 Log **一直未提交**，现已一并冻结（103 行）。**全量 pytest 实测 `938 passed / 1 failed`**（923 → +15 新测试）；唯一失败即上面那条 venv 环境性失败，**与本次改动无因果**；`compileall`、`git diff --check` 干净。**审计方后续动作**：转 W10（τ²-Bench D2 可行性）。已核实 `Recuris/third_party/tau2/{setup.sh, recuris.patch(901 行), upstream.commit}` 齐备，但有**两条约束须先解决**：①clone/install 必须落在 workspace 内，且**不得装进共享 `.venv`**——那会改 `pipFreezeDigest` 从而打挂 `test_baseline.py` 的 pip-freeze 断言，必须用独立 venv；②W7c 未做之前 W9 无法开机。 |
| 2026-09-16 | 主线实验方（隔离 worktree `w2-retrieval-exposure`） | **W0/W1 状态复核：** `a10e95a` clean freeze、W1a 配对协议和 W1b policy scoping 修复均已在当前祖先历史；W1b focused 回归通过。完成 W7c/P3 补强：`--feedback-channels` 及通道 provenance 贯穿 update result、receipt、run/batch/attempt manifest 和 request；加入 add-one/leave-one-out 矩阵驱动；batch 启动捕获 `observed_code_revision`，formal aggregate 对声明/实时 revision 不一致 fail-closed。验证：focused **57 passed**，全量 **948 passed**，`compileall` 与 `git diff --check` 通过。provider run 未启动；主工作树审计方未提交改动未触碰。 |
| 2026-09-16 | 主线实验方（v4 复核） | `git fetch --prune origin` 成功；主工作区当前 HEAD 为 `3c95e12`（`1d4e848` 在祖先历史中），`RSIMem-w2` 已合并该主线且 P2/P3 在 `9edd73d`。P1：按规定 `PYTHONPATH` 前缀验证 `rsimem`、`past_bench`、`run_agent` 均从 `RSIMem-w2` 解析，`test_matching_baseline_identity_passes` 通过。P2/P3：focused **28 passed**，矩阵 CLI 生成 2 add-one + 2 leave-one-out arms；此前全量回归 **958 passed**，`compileall` / `git diff --check` 通过。未改动审计方保护区域的主工作树。 |


---

# 派单 v5（2026-09-16 晚，用户定调：实验由主线跑，审计方做代码）

**分工**：主线 = 跑实验（下述三行）；审计方 = 代码（插桩透明性论证 ✅、
`CampaignLedger` 进行中、之后 retrieval/exposure hook）。Recuris / MemQ 等这三件做完再一起讨论。

| 2026-09-16 | 主线实验方 | **API 吞吐/价格 pilot 汇总完成。** 产物为 `outputs/api_throughput_price_pilot_20260916_778f12a/pilot_summary.md`，仅覆盖 `memory_ability/SM01_preference_adoption`、`gpt-5.6-terra`、`native`，三臂使用隔离 key/port/trace。逐 episode 已记录 wall time、`sum(model_call_usage.duration_ms)`、tokens、provider calls、retries 与 `wall-model` 非模型耗时。cheap：3631.250 s / 3544.887 s 模型、7 x HTTP 503、3 个 usage-incomplete episode；stable：1675.600 s / 1605.115 s、1 x HTTP 403 insufficient balance、1 个 usage-incomplete episode；Tu-zi：2421.240 s / 2339.279 s、1 x ReadTimeout、1 个 usage-incomplete episode。三者均 exit 0 但都**不具完整 usage**；且跨 key/provider，严格只作 infrastructure evidence，**不得进入主表或 formal aggregate**。未记录可审计 provider tariff，故不推导价格。 |

| 2026-09-16 | 主线实验方 | **R7 low-era API pilot 重跑完成。** 新根 `outputs/api_throughput_price_pilot_20260916_low_cd6cdc8/` 与 medium-era `778f12a` 严格隔离；启动 HEAD `cd6cdc8`、`gpt-5.6-terra`、`native`、`reasoning_effort=low`，三臂端口 31000/32000/33000。stable key 先有 HTTP 200/完整 usage 的余额预检；同 root 的复检 90s 无字节超时，实际 stable arm 未见 403。全量 trace 汇总见 `pilot_summary.md`：cheap 1095.803 s（39 calls/2 retries，2 x APIError）；stable 482.348 s（38/3，3 x APIError）；Tu-zi 1087.142 s（39/2，RemoteProtocolError + ReadTimeout）。三臂均有 usage-incomplete episode，仍仅为 infrastructure evidence、不得进主表/aggregate。**路线建议**：stable 是最短墙钟（8.04 min），但每批前须重新确认余额；未记录 tariff/billing，单族货币价格不可得。 |
| 2026-09-17 | 审计方 | ✅ **R9 的 provenance 那一半做完了：`provenance_joins` 从"有通道、无生产者"变成有真实生产者。** **一处对自己此前判断的更正**：我原先写的"边从 `_THIN_EVIDENCE_FIELDS` 的 `source_ids` / `selected_artifact_ids` 采集"是**错的**——读码后发现两个证据平面**早就活着且都在落盘**：写入期 `memory/operation_graph.py`（`live_writeback.py:695-696` 建 recorder/log，桥消费）、取用期 `memory/use_attribution.py`（`MemoryUseEvidence`，桥的 `rsimem_memory_use_evidence.jsonl`）。缺的既不是机制也不是采集点，而是**把两半合成一张图并作为通道值发布**。**新增** `src/rsimem/memory/provenance_edges.py`：`ProvenanceEdge`/`ProvenanceJoinSet`/`build_provenance_joins`/`JsonProvenanceJoinLog`；边类型**不造新词汇**（`derivation` 来自 `parent_operation_ids`，`write_time`/`retrieval`/`injection`/`use`/`outcome` 直接按已有 `OperationKind` 映射，`mutation` 来自 `MutationEdge`；`NONE` 变异与失败操作按语义不产边）；**fail-closed**：声明 `require` 后该族零边 → `ProvenanceStarved`，正对 MemQ"静默零边"。**桥接线**：`hermes_past_bridge.py` 的 `record_memory_use` 复用**本来就为 `resolve_memory_use` materialize 的那张图**（无第二次 materialize）发布，新增可选参数 `provenance_join_path`（默认与其它证据同级）。**未碰 `experiments/adamem/*`。** ⚠️ **一个集成陷阱（已实测无害但必须记住）**：`_trace_paths()` 用 `root.rglob("*.jsonl")`（只按名字排除 `artifacts/`、`ledger.jsonl`），所以新文件**会**被当成 trace path 收进去；实测 `_trajectory_feedback` 只认 4 种 `type`、其余**静默跳过**、不抛，且 trajectory/terminal_outcome 载荷**逐字不变**（已加测试钉死）。**⇒ 剩下的缺口**：冻结解除后要在 `adamem_runtime` 里**按文件名显式读**该文件并在缺料时 fail-closed，"文件存在"≠"通道被支持"（已加测试钉死当前仍升高）。**验证**：新增 `tests/core/test_provenance_edges.py` **22 passed**、`tests/experiments/adamem/test_provenance_joins_trace_tolerance.py` **5 passed**、`tests/hosts` **120 passed**；全量 **1019 passed / 1 failed**（仍是那条 venv `hermes_import_origin` 环境性失败，`RSIMem/.venv` 的 `run_agent` 指向冻结 worktree）。细节见 `docs/retrieval_exposure_hook_plan.md` 新增章节。 |
| 2026-09-17 | 审计方 | 📄 **Recuris 定义步骤完成（`docs/method_extractions/Recuris_extraction.md`，非代码改动）。** 全部结论只来自本地检出 `Study/Recuris` @ `7d3745a`（29,171 LOC）与其自带 docs，**论文 PDF 本轮未读**（已在文中标注）。**三条对实验设计有影响的发现**：①**Recuris 不是"可被 RSIMem 托管的记忆库"，而是同级 agent harness**（自带 runtime、benchmark adapters、splits）⇒ RSIMem 侧产物应是**桥**（`HarnessPort` 协议 + 读回 results/fingerprint/ledger/changelog），不是 `memory_systems/` 里那种薄 policy hook；最省的真实集成路径是 **τ²-Bench**（Recuris 已有 adapter，且正是 W10 已装配的那套）。②**L 轴判据在它自己的文档里被明说**：`driver.py:23-25`「Memory across rounds = files the driver injects every round（latest review + lessons + ledger tail + changelog + regression suspects + bounded same-task evidence）」，`state_md()`（`:6452-6470`）无条件拼这六项，prompt 还要求 "OBEY the lessons" ⇒ **Recuris 原生就是 L≥1**（记忆系统作用域内），不是被我们错标的 L0 方法。③**它的 gates 与我们 layer-2 契约同构**：`held_out_paired_gate`≈`AcceptanceRule`、`gates.Ledger`≈`CampaignLedger`、`fingerprint_verify`（"the prescribed carrier fired at least once"）就是**归因锚点需求**——没有 `query_id`/`source_id`/`decision_id` 这类记录，这条门永远无法满足；另有 `settle.py`（3,274 LOC，已读）是"frozen bytes + 预注册分片 + 精确配对"的纯评测 A/B，无任何跨轮注入。 |
| 2026-09-17 | 审计方 | ⭐ **目标里那个悬而未决的问题有答案了：Recuris 的 L0 消融「需要 patch，不是开关」（`Recuris_extraction.md` §H）。** 三种消融必须分开，只有两种能白拿：①**EM/WM 耦合**消融 = ✅ 受支持开关 `recuris tau2-emonly`（`cli.py:10`；`adapters/tau2/emonly.py:1-12` 明说"Recuris kernel is not imported here, on purpose"）——但它是**另一条轴**（有没有 WM/门/板），不是 L 轴。②**演化有/无** = ✅ 受支持开关 `--rounds 0`（`driver.py:10827-10830`：`start=round_done+1`，`range(1,1)` 空 ⇒ 一轮不跑；`:11022` 只拒 `rounds<0`）——但它把"没有演化"和"没有自历史"**混同**成一臂，因此**区分不了**"产物变好"与"算子因看到自己的历史而变好"。③**L 轴本体**（保留循环 N 轮、但把方法**自己的更新历史**从更新器输入里去掉）= ❌ **完全没有参数化**：六项注入硬编码在两处模板（`:6452-6470`、`:6458-6466`），且 `driver.py` 全部 `add_argument` 里对 `histor\|lesson\|ledger\|state\|memory\|suspect\|changelog` **零命中**（grep 已验）。⇒ **建议的 narrow-only patch**：`state_md()` 收一个默认 `IDENTITY` 的策略参数（默认路径 byte-identical），六项各自独立可关（leave-one-out，只许收窄），**两处模板必须共用同一个对象**（否则消融静默做一半——正是 `hermes_integration` 那"五处站点一条规则"的教训在另一个仓库重演）。⚠️ 这属于改**第三方仓库**，须按 `RSIMEM_MODIFICATIONS.md` 的方式**披露式 patch**，且前置是 W10 的 τ²-Bench。 |
| 2026-09-17 | 审计方 | 📄 **MemQ 适配器契约完成（`docs/memq_adapter_contract.md`）。** 对着 `Study/MemQ` @ `e9c55a2` 逐个核对，**我们上一轮的边确实够喂它**：`compute_bellman_td_and_accumulate(edges, memid_pair)` 要的 `edge={"reward","retrieved_ids","new_mem_id"}`（`bfcl_rl_runner.py:849-853`）正好是我们**取用期边 + 该 episode 新写入的记忆**的投影，`memid_pair[child]=[parents]`（`:912-917`）就是同一个 `retrieved_ids` 的跨 episode 累积。**三条必须 fail-closed 的规则（每条都对应一种"看起来跑过了"）**：①**γ>0 且 λ>0**——`value_driven.py:21` 的**默认 γ=0.0**（shipped YAML 都写 0.5，GPQA 0.35），γ=0 时 `child_q` 项被跳过且每层 BFS 的 `(0·λ)^depth < 1e-12` 直接 `continue` ⇒ **DAG 可证明为惰性，喂对了也没用**；"声明了却无法影响更新"就是信息饥饿，必须报错。②**投影出的 parent 必须能在它的 store 里解析**——MemQ 对 `_store.get(parent_id) is None` **静默 `continue`**，喂错 id 就得到 `td_count=0`（零边失败换个地方复发）。③**缺料必须抛，不能变成空 edges**（`"[MemQ] No edges"` 是伪装成成功的警告）。**另验一条正确性链**：`memid_pair` 必须**按出现次数**累积而非去重；我们的边 id 把 `policy_version` 与 `operation_id` 计入，而 `operation_id` 哈希了含 `episode_id` 的 `OperationContext`（`operation_graph.py:384-403`）⇒ **不同 episode 的同任务产生不同边 id，去重是按出现次数正确的**（会在适配器里补回归测试，而不是只留一句注释）。**诚实说明**：本轮两条都是**定义**（文档），适配器**代码尚未写**；MemQ 无 `tests/`、需外部 LLM+embedding provider；`persistence` 钩子仍只读，但 MemQ 自持 store，故不在第一条可跑通路径的关键路径上。 |
| 2026-09-17 | 审计方 | ✅ **MemQ 那一半从"定义"变成"可执行"：新增 `src/rsimem/memory_systems/memq/projection.py` + `tests/core/test_memq_projection.py`（25 passed）。** 提供 `project_memory_edges`（每个被判分 episode 一条 reward 边）、`project_memid_pair`（复刻 `memid_pair[key].extend(values)` 的**累积而非去重**语义 + 10000 的 FIFO 容量）、`memq_update_input`（**可直接交给 `compute_bellman_td_and_accumulate` 的 drop-in 载荷**：`edges` 是 `{"reward","retrieved_ids","new_mem_id"}`，`memid_pair` 是 `{child:[parents]}`）。**三处 fail-closed 在代码里落地，且我把规则一说得更准了**（此前文档把 γ=0 说成整体惰性，**不准确**）：γ=0 时**死的是两半**——child bootstrap（`if child_id and gamma > 0`）与 BFS（`(γλ)^depth < 1e-12` → `continue`），而**`retrieved_ids` 那半仍然更新 parent**（那正是 MemRL 单步，是合法臂而非坏臂）。因此默认 `require_structure=True` 直接抛 `MemQStructureInert`，只有显式 `require_structure=False` 才允许 γ=0 臂，并在载荷里如实报 `dag_is_live: false`。**另外两处把"缺失"与"空"分开**：`new_memory_ids` 里**缺键**（从未记录）抛 `MemQUnresolvedNewMemory`，而显式 `None`（确实没造记忆）照常投影为 `new_mem_id: None`；未判分 episode（`outcome_success is None`）抛 `MemQRewardUndefined`，**不默认成失败**（默认奖励就是凭空造 TD 目标）。还有 `effective_depth()`：按 MemQ 自己的 `< 1e-12` 停止规则反算**实际推进深度**，免得把 `structural_max_depth: 7` 读成"信用传 7 跳"（γ=0.05/λ=0.05 时实际只有 4）。**故意不注册进 `memory_systems/registry.py`**：那里的 `capability_for` 列的是 RSIMem runtime 能驱动的 memory **backend**，MemQ 不实现 `MemoryBackend`（自持 store 与循环），加进去等于声称一件不真的事。 |
| 2026-09-17 | 审计方 | ✅ **step 3 的 exposure 半边接完了；同时更正了我此前对落点的错误判断，并发现 exposure 本来就是两半。** **更正**：第 9/10 轮我写「exposure 应接在 `_native_semantic` / `_native_procedural` 的装配处」是**错的**——按行号核对后那是**比较基线**：`:1388` `baseline = _capture_native(...)`、`:1408` `candidate = _capture_adapter(...)`、`:1413` `_surface_checks(baseline, candidate)`。在 `_native_*` 收窄等于把基线一起收窄 ⇒ **伪造等价结论**，且 `native` 模式下候选本身就是 `_capture_native`（`:1410`/`:1412`）⇒ 两臂同时被改、变量不单一。**native 参照面必须永远原样。** **真正落点 = 7 处 `mark_injected(...)`**（既决定模型看到什么、又产出注入证据）。 **接线**：一条规则 `_exposed_indices`（`:321`，先按 `per_source_quota[source]` 截断，再用**已有的** `apply_char_budget` 花 `max_context_chars`，**只删不重排**，`is_identity` ⇒ 原样返回全部下标）+ `_exposed_hits`（`:345`）；**7 个注入点全部改道它**，因为 `mark_injected` 的 `artifact_ids`/`content_chars` **就是曝光证据**——只渲染一部分却按全量记 `INJECTED` = 宣称一次没发生的曝光。源名 `EXPOSURE_SOURCES = (memory,user,episodic,skills)`；未列出的源**不被清空**，未知源**报错**。 ⚠️ **限制（已写进 docstring）**：`max_context_chars` **按站点分别生效**、不是跨源全局预算（全局预算需要跨源花费顺序 = `render_order`，**尚未消费**）。 ⚠️⚠️ **第二个发现：exposure 本来就是两半，且两半读不同配置。** **行为半** = 我这次接的 `selection_policy.ExposurePolicyBody`（字符/每源配额/顺序）；**证据半** = **早就有且是活的** `memory/exposure_policy.py:DeterministicExposurePolicy`（token 预算 / `max_artifacts` / `mode`）→ `ExposureDecision`(含 `decision_id`) + `InjectionReceipt`(含 `render_fingerprint`)，在桥里 `hermes_past_bridge.py:389` 构造、`:1375-1382` 绑回执、`:1383` 记入 policy evidence。**桥是事后观测**（`:1355-1375`：拿已渲染的 prompt，用 `hit.artifact.content in prompt` 反查 artifact，再 `decide()`）。**好消息**：桥用**默认配置**（不设上限）⇒ `decide()` 总是全选、只记账，所以我收窄后它反查到的 artifact 自然变少、**回执仍然忠实**，两半不互相撒谎。**真缺口**：桥记的 `decision_id` 出自**默认配置**，**表达不了真正收窄这次曝光的策略** ⇒ "决定"与"记账"不同源。三个待决点已写进 `retrieval_exposure_hook_plan.md`：①让桥读同一个 body；②**单位必须显式决定**（行为半是**字符**——`_SEMANTIC_LIMITS` 与 `_render_semantic_block` 都是字符；证据半是 **token**——直接把 `max_context_chars` 塞进 `max_tokens` 就是谎报单位）；③`per_source_quota` 映射到"按 namespace 的 `max_artifacts`"（桥正好按 namespace 分别 `decide()`，映射自然）。**硬条件不许破**：恒等策略下**不得新增任何事件/回执** ⇒ 规则定为「只有策略真的收窄了才产出 decision/receipt」。**故意不在本轮半做**（半做会得到"看起来统一、实际两套单位"的更坏状态）。 **step 4 五组验收**：新增 `tests/hosts/test_host_exposure_policy.py`（**20 passed**；**注意**原文件名与既有的 `tests/components/thin_layer/test_exposure_policy.py` 撞名导致全量收集报错，已改名）——选择（quota/预算/不重排/未知源/不能放宽）／**证据只报被曝光的 artifact**／**无 policy 时渲染文本与注入事件逐字不变**／**装策略后 AdaMem `request_digest` 仍 = 冻结钉子 `278d246e…`**（并验 feedback builder 不读该策略）／**结构守卫** `mark_injected` 数 == `_exposed_hits` 数（7==7），**已用变异源实测**：加一个绕过 helper 的注入点会让它变红。**已验证的派生影响**：收窄候选面会让 `_surface_checks` 报不等价——这是**正确的**（收窄臂本就该不同）；硬条件只在无 policy 一侧要求逐字相同。 **测试**：`tests/hosts`+`tests/core`+`thin_layer` **739 passed / 1 failed**（仍是 venv `hermes_import_origin` 环境性失败）。 **未碰 `experiments/adamem/*`**（仅在测试里**只读**导入 `build_pure_process_feedback`，用于证明它不读该策略）。 |
| 2026-09-17 | 审计方 | ✅ **`resource_telemetry` 的生产者也做完了（目标里点名的第二个通道缺口）。** 新增 `src/rsimem/memory/resource_telemetry.py` + `tests/core/test_resource_telemetry.py`（**21 passed**）。**两条诚实规则**（这模块不只是个 `sum()`）：①**`None` = 没测到，永远不等于 0**——与 `campaign/ledger.py:ResourceSample` 已有的规则一致；②**部分和绝不当作总数发布**：5 个操作里只有 3 个报了 token，则 `total(tokens)` 是 `None` 而 `coverage()` 说 3。理由很直接：**挂着「总数」名字的部分数字会被读成完整**，而一个成本感知的方法会照着它做预算，等于悄悄漏掉半个 run。**词汇表防漂移**：字段集 = `RawResourceUsage` 的字段 + recorder 的 `latency_ms`，并且在 import 时**与那个 dataclass 对账**（`_assert_vocabulary_matches_usage`）——`RawResourceUsage` 以后加字段，这里会**报错而不是静默忽略**（有测试钉死）。**已接进活路径**：与 provenance 同一个图站点（`hermes_past_bridge.py` 的 `_publish_provenance_joins` 现在同时写 `rsimem_resource_telemetry.jsonl`），新增可选参数 `resource_telemetry_path`；是**快照**（原子整体替换）而**不是 append 日志**，因为总数一旦部分化就无意义。**⚠️ 诚实说明（现状）**：活路径上 **token 字段从来没被供过**（`live_writeback` 从不传 `usage=`，`RawResourceUsage` 的 token 字段因此是 `None`），所以 `total(input_tokens)` 是 `None`、`require({TOKENS})` 会**正确地报饥饿**；**唯一在未接线 run 上可满足的族是 wall time**（`latency_ms` 由 `operation_scope` 自己计时，见 `operation_graph.py:807-846`）。**⚠️ 与两个适配器的关系（诚实版）**：`resource_telemetry` **Recuris 和 MemQ 都不需要**（第 11/12 轮各自核实过：Recuris 无成本遥测，MemQ 记录 token 但更新不读）——它服务的是**成本感知的方法**（EvolveMem 的 42 字段 θ / EvolveLab 的算子）。目标点名了它，所以按「通道缺口」关闭；但它**不在两个适配器的关键路径上**，我不把它算作「能喂 Recuris/MemQ」的进度。**新增/修改**：`resource_telemetry.py`（生产者 + 快照 + `ResourceTelemetryStarved`）、`hermes_past_bridge.py`（同站点接线）、`test_resource_telemetry.py`（21）、并把第 11 轮那个「额外证据文件不得扰动既有通道」的容忍性测试**扩展到遥测文件**（该文件也无 `type` 键 ⇒ 被 `_trajectory_feedback` 静默跳过，6 passed）。**未碰 `experiments/adamem/*`。** |
| 2026-09-17 | 审计方 | 📄 **Recuris 适配器的「读回」契约已定义（`docs/recuris_adapter_contract.md`），并明确两个方向并不对等。** **方向**：①**RSIMem→Recuris**（喂任务）需要 **Recuris 侧的 benchmark adapter**，而它只带了 `tau2`/`tb21`/`skillflow`（`src/recuris/adapters/`），且其 `docs/architecture.md` 明说 adapter 只做消息形状翻译、"**No benchmark is modified**" ⇒ **属第三方工作**，PAST-Bench 没有它的 adapter；②**Recuris→RSIMem**（把一次 Recuris run 读回成证据）**只在我们这侧写文件读取器就行** ⇒ **本轮把②定清，①的前置是 τ²-Bench（Recuris 已适配、且正是 W10 已装配的那套）**。**已核实它写什么**（不执行、只读码）：`results.json`（或 run 目录取最新 `*.json`）根是 `{"simulations":[...]}`，每条 sim 带 `task_id`/`trial`/`seed`/`reward_info.reward`/`termination_reason`/`messages`/`extra_body`/`reasoning_effort`（`tools/scorecard.py:115-125`、`:144-150`；`tools/avgk.py:47-59`）；另有 `fingerprint.jsonl`；以及 meta-agent 每轮的 `state.md`/`evidence.md`/`evidence/task_<id>.md`/`history_index.md`/`regression_evidence.md`。**⭐ 两条 fail-closed 规则是 Recuris 自己的代码教给我们的、且与我们的纪律同构**：①**不完整的 trial 矩阵必须拒收而不是平均掉剩下的**——`tools/avgk.py:43` 的 `ResultValidationError` 原话是 "not a complete, scoreable trial matrix"，这正是我们 `resource_telemetry.total()` 拒绝部分和的同一条规则（**部分数字挂着平均/总数的名字会被读成完整**）；②**必须带上 fingerprint，且没有它就不许归因**——`metaagent/gates.py:89-97` 的 `fingerprint_verify` 要求"被指定的载体至少触发过一次"，否则"分数因无关原因变好也会被记到它声称修好的机制上，下一轮就建在假诊断上"；所以读取器要把 fingerprint 当证据报出来，不能让分数单独说话（这也是它 `scorecard` 拒绝"先印分数"的原因）。**映射**（§4）：`E`→ORGANIZATION+写入期边、`ρ`→RETRIEVAL+EXPOSURE（正是 hook 刚解锁的两个薄组件）、`C`→USE、包文件→PERSISTENCE（native 路由仍只读）、`held_out_paired_gate`→`AcceptanceRule`、`gates.Ledger`→`CampaignLedger`、`fingerprint_verify`→归因锚点+providence 边、`results.json` 的 sims→`terminal_outcome`+`trajectory`、`state.md` 及五个同伴→**L 轴输入面**。**⚠️ 不许混同**：`--rounds 0` 与 `tau2-emonly` 都是**受支持开关**，但前者把「没有演化」和「没有自历史」混成一臂、后者改的是 `M` 里有哪几个组件，**都不是 L 轴消融**；L 轴仍需**披露式第三方 narrow-only patch**（`state_md()` 六项无任一被 `add_argument` 把守）。**诚实说明**：本轮只读码、**未执行**任何 Recuris 代码；Recuris **无测试套件**；已发布的 champion 包是**手工演化**的，重跑循环未必复现它。 |
| 2026-09-17 | 审计方 | ✅ **Recuris 适配器的「读回」那半边**实现**了：`src/rsimem/memory_systems/recuris/reader.py` + `tests/core/test_recuris_reader.py`（**29 passed**）。**它拒收的每一条都抄自 Recuris 自己的校验器，不是我自定的宽松规则**：缺失/重复/越界 trial（`tools/avgk.py:682-716`）、无数字或非有限 reward（`:694-703`）、task 集与声明不一致且**报出 missing/extra**（`:720-726`）、`info.num_trials` 与要求的试验数不一致（`:627-630`）、完全没有 simulations（对应它「至少一个已判分 episode」的规则）。**fingerprint 规则也照抄**：`read_fingerprint` 与 `fingerprint.aggregate` 同语义（逐行累加 counters + 报行数），`attribution_evidence(carriers)` 在被指定的载体**一次都没触发**时抛 `RecurisFingerprintMissing`——它自己的原话就是「**a run whose score moved but whose fingerprint shows zero mechanism activity is VARIANCE, not effect**」。**❓关键接法**：`terminal_outcome_payload()` 产出的是**我们已有的通道形状**（`graded_episode_count`/`passed_count`/`failed_count`/`outcomes`，每个 episode 一个 `{task_id, passed}`，与 `build_outcome_only_feedback` 逐字同构）⇒ **一次 Recuris run 可以直接落进既有通道词汇，而不是又造一套**。**内容安全**：payload 只有身份/计数/数值，**故意不携带 trajectory**（那是 `trajectory` 通道的事，混进内容安全平面正是 key-based guard 要防的）。**两处我自己纠出来的问题（诚实登记）**：①我原本写了一个「simulation 总数必须等于 tasks×trials」的检查，写完发现它**不可达**（每个 sim 都带 task+trial，且每 task 必须恰好持有 `range(k)` ⇒ 总数由前述检查蕴含），**已删掉并在原处写明为什么不需要**——留着就是"看起来像保险的死代码"；②覆盖它的那个测试其实走的是「trial 越界」路径，**名不副实**，已换成一个**不变量测试**（`episode_count == len(task_ids) * required_trials` 且每 task 的 trial 恰为 `[0..k-1]`）。**已知限制（写进文档）**：不传 `expected_task_ids` 时**无法发现"整个 task 缺失"**（只有观测集可比），这正是 `avgk` 要拿 manifest 对账的原因。**方向提醒**：这是 **Recuris→RSIMem** 那半边；**RSIMem→Recuris** 需要 Recuris 侧 adapter（第三方），近期唯一同跑路径仍是 τ²-Bench（W10）。**未碰 `experiments/adamem/*`。** |
| 2026-09-17 | 审计方 | ⭐ **MemQ 那条链现在有端到端证据了**：新增 `tests/core/test_memq_chain.py`（**8 passed**），用**真实 recorder 录出的操作图**（含 artifact 节点、write-time 写入、retrieve→inject→use→outcome 的真实哈希 operation id）+ **真实 `MemoryUseEvidence`** 走完整条链：图 → `build_provenance_joins`（**两类边都在**：`WRITE_TIME` 来自操作图、`RETRIEVAL` 来自取用期证据；且 `retrieval.parent_id` 与 `write_time.operation_id` **确证互不相同** = 归因锚点没被合并）→ `project_memory_edges` → `memq_update_input`，断言**逐字得到 MemQ 的形状**：`edges == [{"reward":1.0,"retrieved_ids":["mem.parent.v1"],"new_mem_id":"mem.child.v2"}]`、`memid_pair == {child:[parent]}`、`dag_is_live`/`bootstrap_is_live` 为真。**负例与正例同等重要**（三条都在链上被拦住而不是交出"看起来没问题的载荷"）：缺料 → `ProvenanceStarved`；**γ=0（MemQ 自己的默认！）→ `MemQStructureInert`**；喂 operation id 当 memory id → `MemQUnresolvableMemory`。**另加一条上游契约守卫**：`test_the_payload_keys_are_the_ones_memq_indexes` 直接读 MemQ 源码（`MEMQ_ROOT`，缺检出则 skip），断言 `compute_bellman_td_and_accumulate` 里的 `edge["reward"]`/`edge.get("retrieved_ids")`/`edge.get("new_mem_id")`/`if parent_id in dag:` 四个片段仍在——**防的是上游漂移**（它改了键名，我们就静默不再被消费、`td_count` 掉到 0 而 run 仍报成功）。**诚实边界**：本测试**没有**调用 MemQ 自己的 `compute_bellman_td_and_accumulate`（那需要它的 store + provider，且 MemQ 未安装、我们测试不能依赖外部检出路径），所以它证明的是**载荷契约**，不是「MemQ 真的更新了 Q」。顺带删掉一条我在上游守卫里写出的恒真断言（`assert ... or True`）——那属于"看起来像检查的死代码"。 |
| 2026-09-17 | 审计方 | ✅ **第 12 轮发现的那个缺口（exposure 两半读不同配置）**已修**：现在"决定"与"记账"是同一份策略。** 三个待决点逐个落地：**①单位**——给引擎加**独立的** `ExposurePolicyConfig.max_chars` 与 `ExposureDecision.budget_chars`，**不把字符塞进 `budget_tokens`**（宿主原生单位是字符 `_SEMANTIC_LIMITS`，混用即谎报单位），`decide(...)` 新增 `artifact_char_counts`/`budget_chars`，两个预算各自独立约束选择；**②硬条件**——`budget_chars` **只在被使用时**才进入 `extra_identity_payload` ⇒ **所有没有字符预算的既有 decision 的 `decision_id` 一位都不动**（测试同时钉 payload 逐字相等与 id 相等）；**③粒度**——`per_source_quota[namespace]` → `max_artifacts`（桥本来就按 namespace 分别 `decide()`），并把 `max_artifacts` 校验从 `< 1` 放宽到 `< 0` 以表达"配额 0 = 什么都不暴露"（负数仍拒）。**桥侧**新增 `_exposure_config(namespace)`（恒等 ⇒ 返回引擎默认配置，故逐字不变）与 `_exposure_char_counts(artifact_ids, retrieved_hits)`（成本取自 hit 内容长度；拿不到就返回 `None`，让引擎**报错**而不是把没施加的预算记成已施加——与 `truncate_candidates` 的 "a score floor needs scores" 同规矩）。**⭐ 一个刻意的取舍（已写进 `_exposure_config` docstring）**：装了 `is_identity` 的 body **在 decision 里不可见**（连它自报的 `policy_version` 也不记），因为"装了不收窄的策略不得移动任何 `decision_id`"是硬条件；decision 的职责是记录**收窄了**这次曝光的策略。**⚠️ 顺手修掉一个真 bug（被 host 集成测试当场抓到）**：`bind_injection` 那处原有的**函数内局部 import** 会遮蔽模块级同名导入，导致函数更早处使用 `DeterministicExposurePolicy` 时 `UnboundLocalError`（5 个测试变红）⇒ 删除多余局部 import。**验收**：新增 `tests/hosts/test_exposure_policy_unification.py`（**15 passed**，含"有字符预算但无成本 ⇒ 报错"、"配额 0 ⇒ SKIP 且理由 `budget_exhausted`"、"回执绑定的是收窄后集合"、"策略变化后 `decision_id` 确实改变"）。全量 **1143 passed / 1 failed**（仍是 venv `hermes_import_origin` 环境性失败）。**未碰 `experiments/adamem/*`。** |
| 2026-09-17 | 审计方 | ✅ **Recuris 适配器的第二半（目标原话里的「`CampaignLedger` as its cross-round record」）实现**了：`src/rsimem/memory_systems/recuris/ledger_bridge.py` + `tests/core/test_recuris_ledger_bridge.py`（**24 passed**）——把每个被 gate 的 Recuris round 表达成 `CampaignLedger` 的 `UpdateAttempt`，于是 **Recuris 的 campaign 与我们的 campaign 落进同一本跨轮台账**。**映射（每条都对着源码核过）**：①版本身份用**它自己的命名** `versions_dir/f"M{rnd}"` ⇒ `candidate_policy_version="M{rnd}"`、parent `=M{rnd-1}`（`driver.py:9680`；且它 `refusing to overwrite immutable package version`、并校验候选字节仍等于评测放行的 tree digest）；②它**以每事件一个原子文件为权威、`ledger.jsonl` 为派生视图**并会重建，缺原子件时 `refusing unsafe resume` ⇒ 我们的默认读取器读 `ledger_events/*.json`，并把文件名与 `sha256(event_id)` 对账（与它自己的检查同款）；③`plan_summary[].component/cluster/fixes` ⇒ `attempt_key=(component, action, target)`（它按 `(cluster_id, carrier, primitive)` 禁复，形状相同；**一个 cluster 一条**）；④gate 判决里的数字 ⇒ `decision_evidence`（bool 不算数量、二元 `ci` 展平成 `_low/_high`、嵌套映射加前缀）；⑤`ceilings` 是 record 里 `verdict` 的**兄弟**（`driver.py:10379`）⇒ 记成 `ceilings.<name>` 而不是丢掉；⑥该轮自己的配对净值 ⇒ `resolve(observed_delta)`（**它已经量过了，丢掉就是浪费 campaign 自己的测量**）；⑦它不报成本 ⇒ `ResourceSample()` 全 `None`（未测 ≠ 免费）。**两条测试钉死的区分**：**只有 `ceilings` 不足以让一个判决可校准**（判据是 `verdict_evidence()`——gate 自己的数量——为空即拒，而 `ceilings` 仍照记）；**有数量但没有净值的轮次保持 unresolved 而不是归零**（缺测量不是测到的零效应）。**拒收项也抄自它自己**：文件名与事件 id 哈希不符、重复事件、`round:<rnd>:<outcome>` 与内容不符、outcome 不在 `accepted/rejected/converged`、`fixes` 不是字符串（**它写的是 action 名；把一个 plan 形状的 dict 强转成字符串会铸出一个看起来合理的 ban key——这是测试逼出来的真改进**）、以及 verdict 里带上它刻意剥掉的私有 dev 矩阵（`private_gate_fields`）。**诚实边界**：仍未执行任何 Recuris 代码；本桥证明的是**记录映射**，不是"Recuris 跑过一轮"；RSIMem→Recuris 那半仍需第三方 adapter（τ²-Bench/W10）。全量 **1167 passed / 1 failed**（仍是 venv `hermes_import_origin` 环境性失败）。**未碰 `experiments/adamem/*`。** |
| 2026-09-17 | 审计方 | ✅ **Recuris 适配器的最后一块（目标原话的「organization component」）实现**了：`src/rsimem/memory_systems/recuris/organization.py` + `tests/core/test_recuris_organization.py`（**17 passed**）——把一个 round 的 `plan.json` 变成 **ORGANIZATION 证据**，于是 Recuris 的「写卡片」与我们自己的 organization 路径受**同一套薄层契约**审计。**映射**：它的 `M=(E,W,rho,C)` 干净地落到我们的组件上——**`E` = ORGANIZATION**（从既往失败蒸馏卡片）、`rho` = retrieval/exposure、`C` = use；能力声明放在其它具体 backend 旁边：`ComponentCapability("recuris-skill-memory-v1","recuris",ORGANIZATION,SEMANTIC,(OBSERVE,CONSOLIDATE),policy_hook=False,evidence_hook=True,"recuris_organization_policy_hook_unavailable")`——因为 plan 是它自己的 meta-agent 写的：**RSIMem 只收窄方法"看得见什么"，从不规定它"被允许做什么"**。字段映射：`clusters[].evidence_tasks`→`source_ids`、`clusters[].fixes[].card_id`→`candidate_artifact_ids`、cluster 与动作计数走 `output_value`（我们的，放外面以免污染契约字段的摘要）。**⭐ 内容安全是「黑名单做不到」的那一半**：一个 fix 带 `sketch`（"what the card will teach, 2-4 sentences"）、一个 cluster 带 `symptom`，**两段散文、名字都无害**，任何基于键的守卫都抓不到——所以本模块**白名单**它读的五个字段（`action`/`card_id`/`em_type`/`trigger_event`/`trigger_tool`），其余**按构造丢弃**；测试证明 sketch/symptom **不会**出现在事件里，也不会出现在观测摘要里。**一个刻意的粒度选择**：**每个被引用的 evidence task 一条观测**（而不是每个 cluster 一条）——薄契约要 `task_id`，诚实的取值是 Recuris 真引用过的 task，而不是把 cluster 打扮成 task；接受的 action 取自它自己的 `ACTIONS_BY_COMPONENT["E"]`，且 `plan_schema.ledger_key(component, action, target)` **就是** RSIMem 用来禁复的那个三元组（**两套词汇本来就是同一套**，第 16 轮的映射由此得到旁证）。**⚠️ 测试又逼出一个真 bug**：`observe` 内部用 `json.dumps` 摘要输入，而我第一版让 `input_value()`/`output_value()` 返回 `MappingProxyType` ⇒ `TypeError: mappingproxy is not JSON serializable`；已改为**普通 dict**（身份由摘要冻结，不由映射类型冻结），并删掉两条我写出的恒真/无用断言。全量 **1184 passed / 1 failed**（仍是 venv `hermes_import_origin` 环境性失败）。**未碰 `experiments/adamem/*`。** |
| 2026-09-17 09:10 | 审计方 | ✅ **W10 的 τ²-Bench 环境装好了（方案 A 第一步完成），并且 Recuris 自己的预检全绿。** 根因：`install_env.sh` 第 1 步 `uv venv` 因为 `.scratch/w10/.venv` **已存在**而退出（脚本 `|| exit 1`），所以 tau2/recuris **从未装过**——我早先"venv 未装完"的说法方向对、原因说错了。现已在**该独立 venv（Python 3.12.4，Recuris 要 ≥3.12；共享 .venv 是 3.11）**里装好 `tau2-bench[knowledge]` + `Recuris[tau2]`，`import tau2, recuris` 均从各自检出解析。**验收用 Recuris 自己的命令**（`TAU2_ROOT=.scratch/w10/tau2-bench recuris check-data --benchmark tau2`）：`Skill Memory packages: _base, skillflow, tau2_airline, tau2_retail, tb21_seed` / `champion integrity: OK (afea57d670a2)` / `tau2 package: importable` / **`agent factory: registers as 'recuris_agent'`** / `splits: tau2, tb21` ⇒ **"Everything this checked is in place."** **全程未碰共享 `.venv`**（这正是当初要独立 venv 的原因：装进共享 venv 会改 `pipFreezeDigest` 打挂 `test_baseline.py`）。 |
| 2026-09-17 09:10 | 审计方 | ⚠️ **更正一条我先前的判断，并据此**不建议**此刻"解除冻结"。** 我先用 `/proc` 扫进程判断 campaign 是否在跑，**结论是错的**：沙箱 `--unshare-pid` 让我只看得见自己的 PID 命名空间（这条陷阱我们自己记过，我还是踩了）。改读**文件系统**后结论相反：`RSIMem-r8-d3d395d/outputs/r8_tuzi_probe_20260917_d3d395d_concurrent04/` 在 **09:02–09:03**（我检查前几秒）仍在写入，sm01/sm02 都在活动 ⇒ **主线正在跑**。它是一个 **同 key 两 family 并发探针**（`probe=same_key_two_family_concurrency`，`retry_of=…concurrent03`），配置：`head=d3d395df…`、`route=https://coding.tu-zi.com/v1`、`model=gpt-5.6-terra`、`reasoning_effort=low`、`runtime=native`、families = SM01+SM02、ports 50000/52000、参考单 family 墙钟 **1866.9s**。今晚序列：`23:13 建立 → attempt01(23:27, 3 文件, 早退) → attempt02(23:58, 103 文件) → concurrent02(00:29) → concurrent03(00:51, 4 文件, 早退) → concurrent04(08:54→now, 94 文件)`；**最后一次 formal 聚合产物仍是 09-16 15:45** 那批 + 16:40 的低耗 pilot；`docs/agent_coordination.md` 里 **09-17 没有主线行**（只有我的）。**⇒ 我的处置**：①**不去动共享 venv**（把 `hermes_agent` 指回主工作区**会**影响他们正在跑的 run，因为那 run 用的就是共享 venv；他们的 PYTHONPATH 虽应优先生效，但"应该"不足以在花钱的飞行中冒险）——等 `concurrent04` 结束或主线性命再恢复；②`experiments/adamem/*` 的冻结**对他们无影响**（他们读自己 worktree 的副本），所以"解除"这件事主要就是 venv + 约定，不是安全边界；③我继续做与共享资源无关的方案 A。 |
| 2026-09-17 09:10 | 审计方 | 🔎 **真 run 验证前的一个必须由用户定的问题：Recuris 默认把三类模型都冻结成 doubao。** 事实（逐行核过）：tau2 参考模型 `doubao-seed-2-0-pro-260215`，且 `adapters/tau2/treatment.py:106-107` 对**非该模型直接 raise**（只能靠环境变量 `RECURIS_TAU2_REFERENCE_MODEL` 改，或走 `--open-downstream` 这条明确标注的开放通道）；formal downstream 也是 doubao + `reasoning=medium`（`metaagent/downstream.py:53-54`）；meta 默认 `doubao-seed-2-1-pro-260628`（`driver.py:107`），但**有** `--meta-model` / `--worker-model` / `--simulator-model` 三个 CLI 覆盖口（`driver.py:10970/10987/10991`）。**⇒ 机制上完全可以用我们的 OpenAI 兼容端点 + `gpt-5.6-terra` 跑一次真 Recuris arm，但那一次就**不是论文的 formal treatment**，只能用来验证"我们的 reader / ledger / organization 能读回真产物"，**绝不能当 Recuris 的结果进主表**。已把此选择交给用户（是用便宜 key 跑、还是有 doubao 端点可用）。L 轴 patch 不依赖这个决定，可先做。 |
| 2026-09-17 09:20 | 审计方 | ⛔ **真 run 验证被一个硬前提挡住：Recuris 的 tau2 arm 把「用户模拟器」冻结成 doubao，而我们手上没有服务 doubao 的端点。** 逐行核过：`adapters/tau2/run.py:_resolve_treatment` 在 `--open-downstream`（唯一允许换 agent 模型的通道）下仍调用 `validate_frozen_treatment(agent_model=PROVIDER_MODEL, user_model=args.user_llm, …)`，而 `treatment.py:105-107` **只要 user 模型 ≠ `openai/doubao-seed-2-0-pro-260215` 就 raise**；不加该 flag 则 agent 也必须 doubao。**实测三条路的模型表**（`/v1/models`，只记数量与是否含 doubao）：便宜 kuaipao **HTTP 200 / 21 个模型 / 无 doubao**（有 `gpt-5.6-terra`、`gpt-5.6-sol`、`gpt-5.5`）；tu-zi **HTTP 200 / 15 个模型 / 无 doubao**；dmxapi **HTTP 401 无效的令牌**（与 key 文件里"暂时不可用"的标注一致）。**⇒ 用现有 key 跑不了一次完整 tau2 run**（用户模拟器 + 断言判定器都停在冻结参考模型上）。**可选出路（请用户定）**：①拿到能服务 doubao 的端点/key；②接受"放宽冻结模拟器"的改动（那是改 `treatment.py` 的校验，等于**非 formal 处理**，要更大范围披露）；③三个模块改用 Recuris 代码路径产出的**真实形状 fixture** 验证（弱一档，我会如实标注）。**注意**：这不影响 L 轴 patch（已做，见下条）。 |
| 2026-09-17 09:20 | 审计方 | ✅ **L 轴 patch 已打进 `Study/Recuris` 并验证通过（用户已授权修改该仓库）。** **改动面极小且已披露**：只改 `src/recuris/metaagent/driver.py`（**+137/−25，13 hunks**）+ 新增一份说明 `RECURIS_L_AXIS_PATCH.md`；已清掉我 import 产生的 `__pycache__`，`git status` 只剩这两项。**内容**：`HISTORY_SECTIONS`/标题表/提示词名表（六项，按 `state_md` 原顺序）；`HistoryPolicy`（只装**被丢弃**的项，**只能收窄不能新增**，默认实例即恒等）；`state_md(suspects, *, policy=None)` 只渲染（并且只**读取**）保留项；新增 `history_prompt_line()` 让 **meta-agent prompt 与 `state.md` 共用同一个策略对象**（这正是我在 `hermes_integration` 学到的"两处模板必须一条规则"，否则消融会静默做一半）；CLI 加 `--drop-history ITEM…`；**仅当真的丢弃了东西**才写 `history_policy.json`（恒等路径**不新增任何文件**，同"identity 不得留下痕迹"的规矩）。**验证（硬条件）**：把 **patch 前**的输出存成 golden（644 B，`scripts/recuris_laxis/state_md.identity.golden`，已入库、非 .scratch），跑 `scripts/recuris_laxis/verify_laxis.py`（用 w10 的 3.12 venv）**fails: 0**：①无 flag 与显式恒等策略都**逐字节等于 golden**，prompt 行不变；②六项**各自单独丢弃都只移除它自己那一段**、不多不少；③丢 `lessons` 会同时去掉 prompt 里的 "OBEY the lessons"、丢 `suspects` 则保留该指令；④`--drop-history` 真的到达策略，且**没有该 flag 的 args 对象即恒等**；未知项 raise。**未覆盖（已在披露文档写明）**：`HISTORY_EVIDENCE_ROUNDS`/`history_index.md` 那条"有界同任务训练证据"是**另一套机制**，本 patch 有意不碰，留给后续。 |
| 2026-09-17 09:25 | 审计方 | ⭐ **上一轮我把 doubao 说成"硬前提"，这个判断是错的，更正：参考模型本来就是环境变量旋钮。** `adapters/tau2/treatment.py:38-40` 是 `MODEL_ID = os.getenv("RECURIS_TAU2_REFERENCE_MODEL", DEFAULT_MODEL_ID)`、`PROVIDER_MODEL = f"openai/{MODEL_ID}"` ⇒ 设 `RECURIS_TAU2_REFERENCE_MODEL=gpt-5.6-terra` 就把**整套 treatment（agent + 用户模拟器 + 判定器）**挪到 terra，而它自己的 `validate_frozen_treatment` **照样通过**（因为 agent 与 user 仍等于"参考"）。我实测三种调用都 `[OK]`：裸冻结路径、显式 terra/terra、以及 `--open-downstream + low`（后者被它按设计拒绝，因为 agent == 参考）。**⇒ 移动模型不需要改它一行代码。** 真正与我们其它行冲突的只有**解码参数里的 `reasoning_effort` 被钉成 `medium`**（temperature/timeout/retries 同为冻结值）。**用户定位（已对齐）**：Recuris 在我们这里只是**一个 baseline**，它内部 frozen treatment 是为它自己论文的内部可比服务的；我们的其它行都在统一模型 + `low`，让它一行跑 doubao/medium 反而是**不公平**。**⇒ 已打 patch 2（披露式、可回退）**：`treatment.py` 默认接受 `reasoning_effort` 为任意字符串或 `null`（网关对 gpt-5.6 家族会拒该参数，省略也是一种配置），`RECURIS_STRICT_TREATMENT=1` **一键恢复原始冻结**；temperature/timeout/retries **故意保留冻结**（不与我们的对比冲突，且保住可复现）。**实测**：默认接受 low/null/medium；严格模式下 low 被拒；对便宜端点（kuaipao）活体探测 `temperature=0.0` + reasoning medium/low/不带 **三种都 HTTP 200**。**披露文档已改为 `RSIMem/。。。/Recuris/RSIMEM_PATCHES.md`**（两个 patch 合一，含"这一行是 Recuris adapted to our model/effort，不是论文原始配置"的明确声明——这是为我们自己的论文诚实）。 |
| 2026-09-17 09:25 | 审计方 | ▶️ **真 run 已启动（后台）**：`recuris tau2 --domain retail --task-ids 0 1 --num-trials 1 --max-concurrency 1 --agent llm_agent`（先跑**裸对照**，无 skill memory，最少活动件），便宜 kuaipao key + `RECURIS_TAU2_REFERENCE_MODEL=gpt-5.6-terra` + `reasoning_effort=low`。启动横幅确认：**`Agent: llm_agent → openai/gpt-5.6-terra`、`User: user_simulator → openai/gpt-5.6-terra`**，`Tasks: 0, 1`，输出到 `<tau2-bench>/data/simulations/rsimem_smoke_20260917_a`。**目的**：拿到真实 `results.json` + `fingerprint.jsonl`，用它们验证我们第 14 轮写的 `memory_systems/recuris/reader.py`（然后才是 skill 臂 + metaagent 轮次去验证 ledger/organization）。**未碰共享 venv、未碰冻结 worktree**。 |
| 2026-09-17 11:10 | 审计方 | 🏗️ **架构澄清 + τ²-Bench 接进我们框架的第一步（用户定调：τ² 不是"借 Recuris 的道"，而是我们框架里要原生支持的第二个数据集；我们自己的方法、AdaMem、MemQ 都要在上面跑）。** 先说清**现状事实**：`src/` 与 `experiments/` 里提到 tau2 的代码是 **0 行**——PAST-Bench 是唯一接进框架的 benchmark（`src/rsimem/benchmarks/past/`：`BenchmarkAdapter` 契约 + `FinalEvaluationRecord` + 通道 F0–F5 + 三行 formal launcher/aggregate），τ² 只在 Recuris 那侧存在。**两条缝已核实**：①我们这侧要提供的是 benchmark adapter（任务/评分 → 我们的证据平面）；②τ² 那侧是 `LLMAgent` + `registry.register_agent_factory`（Recuris 的 `adapters/tau2/agent.py` 是范例）⇒ **方法要在 tau2 里跑，需要给 tau2 写一个"宿主集成"**（把我们的检索/曝光注入它的 system prompt、从轨迹写回），这正是 `hosts/hermes/` 的对应物。**本轮先做"评分/结果"那一半**（用户的原话是"把 tau2 的评分加到我们框架里"），新增 `src/rsimem/benchmarks/tau2/{__init__.py,results.py}` + `tests/core/test_tau2_results.py`（**24 passed**）：读 tau2 的 `results.json`，产出**内容安全**的逐 episode 记录（task_id/trial/seed/reward/passed/termination_reason/duration/message_count + `db_check` 与四类断言的**通过数/总数**）、run 级信息（只留 `git_commit`/`num_trials`/`max_steps`/**agent 与 user 的 llm** 等标识）、`failure_breakdown()`（只数失败的终止原因与未满足断言）以及**既有通道**的 `terminal_outcome` 载荷（一个 episode 一个 `{task_id, passed}`，与 PAST/AdaMem 同形，**不新造词汇**）。**⚠️ 内容危险比 PAST 更大，所以是白名单而不是过滤**：tau2 把**任务正文**（`tasks[].user_scenario`）、**轨迹**（`simulations[].messages`）、**断言原文与理由**（`nl_assertion`/`justification`）与分数**放在同一个文件里**；测试用四段独特散文证明它们**一个都进不了**载荷。**⭐ 一个必须钉住的陷阱（已写成测试）**：`info` 里**没有任务清单**，所以**中途中断的 run 会被读成完整**——我手上真实文件正是这种情况（CLI 要了 task 0 和 1，文件里只有 task 0，reader 默认**接受**）；只有传入 `expected_task_ids` 才会拒收（`missing=['1']`）。这正是 tau2 自己用 `OFFICIAL_FULL_BASE_TASK_IDS` 对账防的事 ⇒ **正式行必须把声明的任务集一路传进 reader**，已写进 docstring 与测试。**真数据验证**：便宜 key + `RECURIS_TAU2_REFERENCE_MODEL=gpt-5.6-terra` + `reasoning_effort=low` 的冒烟 run 里，task 0 **已通过（reward 1.0）**，reader 从**真实产物**里读出 `agent_info.llm = user_info.llm = openai/gpt-5.6-terra`（证明我们的模型确实在跑，且这一记录是内容安全的）。**下一步**：①给 tau2 写宿主集成（在 `LLMAgent` 上挂我们的记忆）+ 行启动器/聚合；②把声明任务集接进正式路径。 |
| 2026-09-17 13:55 | 审计方 | ✅ **τ² 适配的 spike 第一步（工具端口）已完成并跑通**：新增 `src/rsimem/hosts/tau2/{__init__.py,tool_port.py}` + `experiments/tau2/spike_tool_port.py`。**做法**：tau2 的 `Tool.openai_schema` 是 `{"type":"function","function":{…}}`，而 hermes `registry` 把注册项包成 `{"type":"function","function": entry.schema}` ⇒ **内层 dict 直接注册，零翻译**；调用时转发到 tau2 的 `Environment.get_response(ToolCall) -> ToolMessage`。**实测（mock 域）**：tau2 暴露 4 个 agent 工具 → 注册进 hermes 自定义 toolset（`create_custom_toolset`）→ hermes 看到 4 个 schema → `get_users`/`create_task`/`update_task_status` 全部生效，且**直接读 tau2 自己的 DB 存储**确认 `pending → completed`（`RESULT: port works`）。**两个对后续有影响的发现**：①**`environment.get_tools()` 只返回 agent 面向的工具**（mock 4 个；`assert_*` 那些**不是**工具、agent 调不到）⇒ 我们的端口**正好等于 tau2 自己 agent 看到的工具面**，不会把"评测/断言工具"漏给被测方法（公平性 + 不会泄漏验证面）；②**hermes 的 `dispatch` 会把 handler 异常吞成 `{"error": ...}` 工具结果** ⇒ 端口坏掉时**模型侧是安静的**；因此我的冒烟**判据改成读 benchmark DB**（`{"error":…}` 是 truthy，会把失败读成成功——我第一版就踩了这个假阳性并已修），而端口自身的注册/schema 错误是**响亮 raise**。**环境**：hermes 已装进**隔离的 w10 venv（3.12）**与 tau2 共存（`rich` 在该 venv 内 15.0.0→14.3.4，**共享 venv 未动**、冻结 worktree 未动）。**下一步（spike 0b）**：在 mock 上用 `AIAgent.run_conversation`（逐用户回合 + `conversation_history`）驱动 + tau2 `UserSimulator` + 终止判定，组装 `SimulationRun` 调 `evaluate_simulation`，并与 **tau2 原生 `llm_agent` 编排**对齐终止/分数——这是所有后续数字可信的前提。 |
| 2026-09-17 14:10 | 审计方 | ✅ **`update_process_memory` 通道有生产者了（用户指定的第 1 项；这是论文主线通道——"更新器是否看到自己的更新历史"）**：新增 `src/rsimem/memory/update_process_memory.py` + `tests/core/test_update_process_memory.py`（**23 passed**）。**原料**：`CampaignLedger`（`UpdateAttempt` + `observed_delta`），本模块**只读**它——生产者若能凭空造一条 attempt，就能伪造出更新器本应从中学习的历史。**两条规则**（这就是它不是一个 `list(ledger.attempts())` 的原因）：①**窗口要自报是窗口**：payload 带 `window`/`total_attempts`/`truncated`，只留最近 N 条（默认 12，对齐它要替代的记录大小）。Recuris 也注入"最后 12 行台账"但**不说被截断了**，读者会把 12 行当成全部历史。②**缺料是饥饿，不是空记录**：声明后拿到"零条"必须报 `UpdateProcessStarved`，而不是交回空 payload。**三个声明族**：`DECISIONS`（试过什么、过没过）、`RESOLUTIONS`（至少要有一条**真测过**效果——`observed_delta is None` 是"没测"、不是 0）、`BLOCKED`（至少有一条没被接受，do-not-repeat 集才有意义）。**内容安全**：闭合键集 + 只有 id/枚举/数字/布尔（`to_payload` 过 `validate_pure_process_payload`）；**布尔不算证据**（显式拒绝）。**顺带**：本模块开发时踩到与 Recuris reader 同一坑——`MappingProxyType` 不能当 dataclass 默认值，已改为 `None` 哨兵 + 在 `__post_init__` 里冻结。**未碰 `experiments/adamem/*`。** |
| 2026-09-17 14:10 | 审计方 | 📦 **τ²-Bench 正式入库（用户定的规则：只入代码、数据不入库、不打 Recuris 的 patch）**：新增 `benchmarks/tau2-bench/`（`src/` 251 个 .py / 5.0M + `pyproject.toml` + 上游 `README.md`/`CHANGELOG.md`/`LICENSE`），外加 `PIN`（harness `8ebb7499622fc2be9b9d510d6f7a7653461f4f29`、data tag `v1.0.1`、data commit `fc0055dc…`）、`setup.sh`（稀疏 clone 只取 `data/tau2`，临时克隆用完即删，不留嵌套 `.git`；`--check` 报告状态）、`RSIMEM_MODIFICATIONS.md`（provenance + 数据策略 + "本树无第三方 patch"）。`data/`（734M）**移入该目录但被 `.gitignore` 排除**（`TAU2_DATA_DIR` 可覆盖，默认解析 `<该目录>/data`，实测 `retail tasks: 114`）。**⚠️ 一次差点犯下的错（已抓获并回退）**：本地来源树（`.scratch/w10/tau2-bench`，W10 的 `setup_tau2.sh` 产出）**打过 Recuris 那 901 行 patch**（orchestrator 里有 `TAU2_GATE_TERM/_WM/_V5/_A2` 等开关），我**第一遍入库把它一起搬了**；是靠"grep 抄过来的源码里有没有那些开关"发现的，随即在源树 `git checkout -- src/` 还原到 pinned commit 并重新同步 ⇒ **入库的是纯净上游**。理由不是整洁而是可测性：**一行的分数不能取决于另一个方法的 harness 特性**。**须披露的后果**：Recuris 自己的 tau2 run 用的是它打过 patch 的树，我们的是纯净上游；**任务数据完全相同**（同 tag），差的是 harness、不是题目。另：`benchmarks/README.md` 的约定表已补上 tau2-bench（该文件原本就写着"第二个 RSI benchmark 应作为 `benchmarks/` 下的另一个目录，带自己的 provenance 与 license"）。**hermes 装进隔离 w10 venv（3.12）与 tau2 共存；共享 venv 与冻结 worktree 未动。** 全量 **1230 passed / 1 skipped / 1 failed**（同一条环境性失败）。 |
| 2026-09-17 14:35 | 审计方 | 🏛️ **按用户定的原则把"三层正交"落到代码与测试上（benchmark × host × method，各自内部可换）。** **①契约搬家**：`HostAdapter`/`BenchmarkAdapter`/`HostCapabilities`/`AdapterResult`/`BenchmarkSplit`/`MethodCapabilities`… 整份 833 行从 **`benchmarks/past/adapter_contracts.py`**（= 一个 benchmark **拥有**了三方共用的词汇）移到中立层 **`src/rsimem/run_contract.py`**，14 处 import 全部改指（src 7 + tests 7），冒烟与全量复验通过。**②我自己的错也被这条原则抓出来**：`hosts/tau2/tool_port.py` 里 import 的是 hermes 的 `tools.registry`/`toolsets` ⇒ 它其实是 **hermes × tau2 胶水**，却放在以 benchmark 命名的 `hosts/` 子目录里 ⇒ 已改名 **`hosts/hermes/hermes_tau2_toolset.py`**（与 `hermes_past_bridge.py` 同约定），目录删除、docstring 写明"这是允许同时知道两个具体槽位的少数文件之一"。**③新增 4 条可强制的架构测试**（扩 `tests/quality/test_architecture_boundaries.py`，已有 AST import 分析）：`benchmarks/*` 不得 import `hosts/*` 或 `memory_systems/*`；`hosts/*` 触及 `benchmarks/*` **只允许在显式登记的 pair glue 里**（allowlist + 过期条目检查）；**契约不得再被任何槽位拥有**（`run_contract.py` 必须在中立根、且自身不得 import 三个槽位）。**④⭐ 新测试当场抓到两处真实耦合（我此前只查了反方向，漏了）**：`hosts/hermes/hermes_integration.py:122` 直接构造 `build_hermes_native_registry`（native 路由要 hermes_native 后端）、`hermes_past_bridge.py:153/471` 直接 import `static_writeback`（`CompletionClient`/`FrozenUtilityGate`）与 `adamem.adapter`（`AdaMemPolicy`/`bind_to_static_writeback`）⇒ **今天"换一个方法"仍要改 host**。**处置**：按我们一贯做法把它变成**显式的、带理由的 ratchet 清单**（`HOST_METHOD_WIRING`，**断言长度 ≤2 且只许减**），规则对任何**新增**代码立刻生效，债留在明处。**正确修法（下一步）**：把"这一臂用哪个记忆系统"的装配从 host 上移到 run 层（注入 registry / runtime 工厂），host 只保留接口。**⑤顺带的好消息**：契约中立化之后，`hosts/*` → `benchmarks/*` 的 import **现在是空的**（连 past 桥都不再需要 benchmark 的任何 import）⇒ host 侧本来就已接近 benchmark 无关，这正是正交的基础。**测试**：全量 **1234 passed / 1 skipped / 1 failed**（同一条环境性失败）。 |

## R1｜三行 × 26 family × 3 replicate（★ 长作业，约 3 天机时）

| 行 | 含义 | 配对？ |
| --- | --- | --- |
| `AllMemoryOff` | no memory | **不需要**（它本身就是无持久化） |
| `HermesNative` | hermes memory | **需要** `--compare-no-persistence`（为 `AblationLift`） |
| `HermesNative + AdaMem` | 主表 L2 行 | **需要**配对 |

⚠️ **先量再跑**：先用下面的形状**完整跑完一个族 + 一个 replicate 并计时**，按实测单价外推再决定批次。
**不要用旧数字排期。**

## R2｜⚠️ 成本与配置：**实测（第三版，以此为准）**

**结论：一个 8-episode 族 ≈ 18 分钟**（low 档、跑完整族并写出结果）。

**推理档位是硬要求（2026-09-16）**：
`reasoning_effort` 的默认值已由 `""` 改为 **`low`**（`30eb8de`，已披露于
`benchmarks/past-bench/RSIMEM_MODIFICATIONS.md`）。
- **不得显式覆盖成 `medium`/`high`**；
- **medium 时代的数据一律作废，不得与 low 的数据合并**（配置变更 = 不同配置，规则同换模型）；
- 这一个改动同时消掉了三个症状：**913 秒的长调用、每集撞 300s 被截断、以及"看起来卡死"**。

**实测对照（同族、同模型、只改推理档位）**：

| | medium（旧默认） | low（现默认） |
| --- | --- | --- |
| 最长单次调用 | **913.2s** | **154.5s** |
| `>300s` 的调用数 | 有 | **0** |
| 撞 300s 上限的 episode | 有（`wall 300.7s`） | **0** |
| 每集墙钟 | 300.7s / 958s | 192.2s / 85.8s（均自然结束） |
| `sequence_results.json` | 未写出（作业被超时杀掉） | **正常写出** |

**规模估计**：234 个族级 run × 18 分钟 ≈ **70 小时**单线程；8 路并行约 **9 小时**。
两行配对则 ×2。
**⚠️ 此前给过的三版成本数字（4.3h / 350–700h / 129h）全部作废**——前两版基于 agent 空跑，
第三版基于被截断的 run。以本表为准。

## R3｜✅ 唯一可用的调用形状（缺一项就退化成空跑，白烧机时）

```bash
cd <repo>/benchmarks/past-bench          # ← 必须从基准根跑：bootstrap 命令是相对路径
<repo>/.venv/bin/past-bench evolve \
  --family memory_ability/SM01_preference_adoption \  # ← 必须含 ability 目录
  --agent hermes --model gpt-5.6-terra \
  --registry <repo>/benchmarks/past-bench/configs/agents.yaml \
  --config   <repo>/benchmarks/past-bench/config.yaml \
  --runtime local \                       # ← 默认 container 直接报错
  --sandbox --sandbox-tools --no-judge \  # ← 少了它 agent 拿地板分 0.2，对照变同义反复
  --api-key <便宜key> --base-url https://kuaipao.ai/v1 \  # ← 两个都必须显式传
  --rsimem-mode native|native+ledger \
  --trace-dir /abs/path
```

**为什么必须显式传 key+url**：agent 侧 `resolve_provider("auto")` 的优先级是
`auth.json.active_provider` → 显式 CLI key/url → `OPENAI_API_KEY`/`OPENROUTER_API_KEY`
→ provider-specific key → 兜底。**环境变量传不进 agent 子进程**；只传 `--base-url` 不传
`--api-key` 会得到一个无凭据的调用 ⇒ **401**。
`provider: openrouter` 在 trace 里只是**"通用 OpenAI 兼容客户端"的标签**，**不是**去了 openrouter.com。
（审计方为此白跑了好几轮，见 §8 Log。）

## R4｜基础设施四条坑（今天全部踩过）

1. **长作业必须用受管后台作业**：沙箱 `bwrap --die-with-parent` 会让 `setsid`/`disown`
   起的进程在工具调用结束时**被连带杀掉**。
2. **`pgrep` 看不到作业进程**：沙箱 `--unshare-pid` ⇒ 每个工具调用独立 PID 命名空间。
   **只能看文件系统判进度**（日志/trace 计数），别用 `pgrep` 下结论。
3. **`api_key.md` 要按块解析**：文件里有 5 组；第一组不可用、第二组是备用（tu-zi）、
   **第三组"可用，便宜api"是要用的**（kuaipao）。按 `key:` 首次匹配会取错组。
4. **受管作业的预算要按实测速率给**：审计方给了 2 小时，而单臂需要更久 ⇒ 被超时杀掉。

## R5｜审计方在改的文件（请勿并发改）

- `docs/instrument_transparency.md`（已完成并提交）
- 接下来：`src/rsimem/campaign/**`（`CampaignLedger`）
- 以及此前的 `memory_systems/**`、`memory/feedback_channels.py`

## R6｜两条给主线的口径提醒

1. **模型已换 `gpt-5.6-terra`**，旧 manifest 会被 frozen-model 断言 fail-closed 拒绝（有意）。
2. **解读 trace 要按 `usage_purpose` 拆**：agent 自己会发起记忆复盘调用
   （`usage_component=memory_controller`、`usage_purpose=background_review`），
   **与 `rsimem_mode` 无关**，但计入耗时与 token。

---

## R7｜⚠️ **API pilot 必须在 low 档下重跑**（在铺开之前）

**为什么必须重跑**：已完成的 pilot
（`outputs/api_throughput_price_pilot_20260916_778f12a/pilot_summary.md`）是在 **`medium`** 档下跑的
——它的输出根引用 `778f12a`，而 `reasoning_effort = low` 是之后才落地的（`30eb8de`）。
按 **R2** 的纪律，**medium 时代的数据作废、不得与 low 合并**，所以那份 key 排名**不可用于选路**。

**尤其是**：cheap 臂出现 **7 次 HTTP 503**。这很可能正是"长推理流把连接拖垮"——而 low 会改变这个行为，
所以三家的**相对排名可能变**。旁证：审计方在 low 档下实测 cheap key 单族约 **1080s（≈18 分钟）**，
而该 pilot 的 cheap 臂在 medium 下是 **3631s** ⇒ **low 比 medium 快约 3.4 倍**。

**做什么**：
1. 用**同一个 pilot 驱动**，在**当前 HEAD**（含 low 默认）上重跑；
2. 三臂并行、**隔离 key / port / trace**（沿用上次的方法，那部分是对的）；
3. **必须用新的 output root**（如 `outputs/api_throughput_price_pilot_<date>_low/`）。
   旧的那份**保留为 medium-era provenance，不得合并**；
4. 在 summary 里**写明 HEAD 与 `reasoning_effort`**——这次的教训就是"数据跑在哪个配置上"没写清楚。

**先确认一件事**：stable（贵）那臂出现过 **`403 insufficient balance`**。
**重跑前先确认该 key 的余额**，否则会把"余额耗尽"误读成"慢/不稳"。

**预期**：low 档下单臂约 **18 分钟**，三臂并行**整轮 < 30 分钟**。
若某臂显著慢于这个量级，**那本身就是结论**（说明该路由承受不住真实负载）。

**判据（每臂都要报）**：wall / `sum(model_call_usage.duration_ms)` / tokens / provider_calls /
retries / **wall − model（非模型耗时）** / HTTP 错误分布；
最后给出"**选哪个 key** + 单族单价与墙钟"的建议。

**上一版 pilot 的读数（medium-era，仅作对照、不可用于决策）**：

| 臂 | 墙钟 | 模型时间 | 非模型 | 错误 |
| --- | --- | --- | --- | --- |
| cheap | 3631.3s | 3544.9s | 86.4s | 7× HTTP 503 |
| stable（贵） | 1675.6s | 1605.1s | 70.5s | 1× 403 insufficient balance |
| Tu-zi | 2421.2s | 2339.3s | 82.0s | 1× ReadTimeout |

（三者都各有 1–3 个 usage-incomplete episode。）
**附带确认**：非模型开销每臂仅 70–86 秒 ⇒ "沙箱/setup 很慢"已被两份独立数据否定。

---

## R8｜**主线主实验：三条件 × 3 replicate × 26 family，单一路由（tu-zi）**

用户定调（2026-09-16）：**实验由主线跑**；本轮用 **tu-zi** 一条路由跑完三个条件。

### 矩阵

| 条件（= 主表三行） | 每个条件 |
| --- | --- |
| `AllMemoryOff`（no memory） | 26 family × **3 replicate** |
| `HermesNative`（hermes memory） | 26 family × 3 replicate |
| `HermesNative + AdaMem` | 26 family × 3 replicate |

合计 **234 个族级 run**。用**各自现有的 per-condition launcher**，并为每个条件**冻结一份 manifest**。

### ⚠️ 三条不可违反

1. **单一路由**：全部用 tu-zi（`api_key.md` 块2，`base_url = https://coding.tu-zi.com/v1`）。
   **不得按 replicate 或条件换 key**——三行要互相比较，混路由会把"路由差异"混进"行差异"；
   而 replicate 之间混路由会把基础设施差异混进方差。
2. **`reasoning_effort` 保持默认 `low`**（`30eb8de`），**显式覆盖 medium/high 一律不接受**。
3. **产物必须可断点续跑 + 逐 replicate attempt-resolution**（pilot 显示每臂都有 2–3 次
   APIError/超时，且**三臂都有 usage-incomplete episode**，所以不可能一次跑完不出错）。

### 先做两个探针（在铺开 234 个 run 之前）

- **探针 1｜单族计时**：确认 tu-zi 单族仍 ≈ **18.3 分钟**（pilot 实测 1095.8s）。
- **探针 2｜同 key 并发度**：在 **同一 key** 上并发 **2 个族**，比较单族墙钟是否退化。
  **这是 pilot 唯一没测到的东西**，它决定 71 小时能不能压到 1–1.5 天。
  若明显退化，则回报实测并行度，我们据此决定是否改用 stable 那条线（pilot 实测 **8.04 分钟**，快一倍多）。

### 记录要求（沿用 pilot 的口径）

每臂每族记：wall / `sum(model_call_usage.duration_ms)` / tokens / provider_calls / retries /
**wall − model** / HTTP 错误分布；并在产物里写明 **HEAD、路由、`reasoning_effort`**（R7 的教训：
数据跑在哪个配置上必须一眼可查）。三条件各自的 `sequence_comparison.json`（配对者）与
`v2-report` 产物要成套，供主表与 `v2_ability_report.json` 使用。

### 与审计方的分工

- 主线：R1–R8 的**跑**；
- 审计方：第 2/3/4 步（retrieval/exposure hook，含**发布 MemQ 需要的两类 provenance 边**）。
- 审计方当前停在**第 3 件第 2 步**（翻 capability 已试做→回退→诊断细化，见
  `docs/retrieval_exposure_hook_plan.md`）。**全量 977 passed / 0 failed，main 可安全合并。**

### R8 附则｜⚠️ 修订一致性：**在铺开 234 个 run 之前必须二选一**

manifest 会记录 `code_revision`，聚合对它**fail-closed**。而审计方接下来要改的正是
`src/rsimem/memory/component_policy.py` 与 `src/rsimem/hosts/hermes/hermes_integration.py`
（retrieval/exposure hook 第 2、3 步）。所以：

- **方案 A（推荐）**：**从冻结 revision 的 worktree 跑**（这正是 `RSIMem-w2*` 那些 worktree 的用途）。
  在该 worktree 里 `git checkout <冻结 commit>` 并配好 `PYTHONPATH`（见 P1），
  这样审计方在主工作区继续改代码**不会影响**这次 campaign。
- **方案 B**：若**从主工作区跑**，则审计方**必须停止一切代码改动**直到 campaign 结束
  （按 tu-zi 单族 18.3 分钟、234 个 run 估算，单线程约 3 天；并行后 1–1.5 天）。
  期间审计方只做**不触碰代码**的工作（文档、分析冻结数据）。

**无论哪个方案，都必须**：campaign 期间不得改 `experiments/adamem/*`、`src/rsimem/**`、
`benchmarks/past-bench/{src,configs}/**`。任一文件漂移都会让聚合 fail-closed——
这是**设计如此**，不是 bug。

**请主线在启动前在本文件 Log 里写明选了哪个方案与冻结的 revision。**

---

## R9｜审计方：第 3 步开始接 `hermes_integration.py`（热区登记，按 R5）

**动的是什么**：`src/rsimem/hosts/hermes/hermes_integration.py` 的 **5 处**检索/曝光点
（`:400`、`:441`、`:612`、`:772`、`:1014`），把 `selected = candidates` 换成经策略计算，
**默认恒等**（`IDENTITY_RETRIEVAL_POLICY` / `IDENTITY_EXPOSURE_POLICY`）。

**同时做两件 MemQ / Recuris 需要的**：
1. **发布两类 provenance 边**（MemQ 的 `provenance_joins` 生产者）：
   写入期来自 `ORGANIZATION.source_ids`，取用期来自 `RETRIEVAL` 的 `query_id → selected_artifact_ids`；
2. **保住归因锚点**：`query_id` / `source_id` / `decision_id` **各自独立**，不合并（Recuris 靠它定位组件）。

**为什么现在可以动**：主线已改为**从冻结 worktree `RSIMem-r8-d3d395d` 跑**（方案 A），
主工作区的改动**不影响**其 campaign。**但严禁改 `experiments/adamem/*`。**

**验收（第 4 步）**：5 组测试，硬条件是「**无 policy 时逐字等于现状**」与「**`request_digest` 不变**」。

---

## R10｜审计方：τ²-Bench 接入 —— ② 运行闭环已跑通（spike 0b 完成）

**状态**：✅ 端到端跑通，**与 tau2 原生参照逐项对齐**。

### 做了什么

把 τ² 从一个「外部 harness」改成我们三槽架构里的 **benchmark 槽**，hermes 当 **host**：

| 文件 | 角色 |
| --- | --- |
| `src/rsimem/hosts/hermes/hermes_tau2_toolset.py` | hermes × tau2 工具口（已有，本轮加**执行日志**） |
| `src/rsimem/hosts/hermes/hermes_tau2_loop.py` | **新**：一集的回合制（谁在什么时候说话、何时结束） |
| `src/rsimem/hosts/hermes/hermes_tau2_agent.py` | **新**：把一个 hermes `AIAgent` 绑成 loop 的 `agent_turn` |
| `tests/hosts/test_tau2_loop.py` | **新**：22 个不依赖 tau2/hermes 的单测（假件注入） |
| `experiments/tau2/spike_episode_offline.py` | **新**：无模型的整条流水线（验证录制 + 真实评分） |
| `experiments/tau2/spike_hermes_episode.py` | **新**：hermes 真跑一集（Option B 全链路） |

三个测试文件都在 `PAIR_GLUE` 白名单里登记（架构测试因此仍然全绿）。

### 为什么是「我们驱动 loop」

τ² 的 `Orchestrator` 假设 agent **每回合只返回一条消息**、由 orchestrator 去执行工具调用；
而 hermes 的 `run_conversation` 是**自己内部跑完整个工具循环**才返回。两者拼在一起会把同一个
工具调用执行两次 —— 第二次会再把数据库改一遍，而且记进轨迹的 tool 结果无法被 evaluator 的
replay 复现（`EnvironmentEvaluator` 不读活的数据库，它**从轨迹重建**环境，再和 gold 比 hash）。
所以 loop 由我们驱动，hermes 的执行日志就是轨迹的真值来源。

### 判定标准（硬门槛）：`evaluate_simulation` 只认两个终止原因

`AGENT_STOP` / `USER_STOP` 之外一律 **reward 0.0**（含 `MAX_STEPS`、`TOO_MANY_ERRORS`）。
也就是说：**终止语义错一点，不会报错，只会得到一个看起来很合理的 0 分**。所以：

- 工具调用/结果的 id 必须配对（replay 靠它对齐）；
- `ToolMessage.error` 必须真实（它喂 `max_errors` 预算）——这个标志在 hermes 的 transcript 里
  **看不到**（hermes 的 registry 把异常吞成 `{"error": ...}` 字符串），只能由工具口在执行时记录；
- host 侧失败（provider 429、迭代预算耗尽、回合没录全）不能混进分数：`EpisodeResult.harness_error`
  单独记录，终止原因按 `AGENT_ERROR`，**聚合时可以据此剔除，而不是把它平均进某个条件的能力**。

### 实测结果（cheap key `kuaipao.ai/v1` + `gpt-5.6-terra`，2026-09-17）

**A. 无模型流水线**（`spike_episode_offline.py`，mock/`create_task_1`）：

```
termination = user_stop   reward = 1.0   db_match = True   harness_error = None
```

**B. hermes 真跑一集**（`spike_hermes_episode.py`，同一任务）：

```
[0] AssistantMessage  'Hi! How can I help you today?'      <- tau2 的固定开场白
[1] UserMessage       'I need to create a task called "Important Meeting" for user_1.'
[2] AssistantMessage  calls=['get_users']                  <- hermes 自己决定先查
[3] ToolMessage       '[{"user_id": "user_1", ...}]'
[4] AssistantMessage  calls=['create_task']
[5] ToolMessage       '{"task_id": "task_2", "title": "Important Meeting", ...}'
[6] AssistantMessage  '{"message":"Created task ... for user_1 ...","task_id":"task_2"}'
[7] UserMessage       '###STOP###'

termination = user_stop   reward = 1.0   db_match = True   harness_error = None
```

对照 `spike_native_reference.py`（tau2 自己的 orchestrator + 自己的 LLMAgent，同一任务）：
**8 条消息、`USER_STOP`、reward 1.0、`db_match=True`** —— 逐项一致。（第 [6] 条回复是 JSON，
是 tau2 自己的 agent instruction 里 “Always make sure you generate valid JSON only” 造成的，
说明我们用的是 tau2 原文 prompt 而非改写。）

### 两个已知限制（写在这里，避免以后当成 bug）

1. **hermes 的工具注册表是全局的**：`register_tau2_toolset` 按工具名覆盖 forwarder，
   所以**一个进程同一时刻只能跑一集**（或需要 per-agent registry）。campaign 若要多进程并行，
   每集一个进程即可。
2. **每个 hermes 回合 ≈ 1–3 分钟**（cheap key，low effort）。mock 这一集从 14:33:35 到 14:34:34
   ≈ 1 分钟，其中 2 次工具调用。

### 下一步（按与主线约定的顺序，② 已完 → 立刻 ①）

**① host → method 注入重构**：把「这一臂用哪个记忆系统」的决定从 host 内部搬到 run 层。
现在 host 里还有 2 处方法接线（`hermes_integration.py:122` 的 `build_hermes_native_registry`、
`hermes_past_bridge.py:153/471` 的 `static_writeback` + `adamem`），把它们移出去后，
`HOST_METHOD_WIRING` 上限从 2 降到 0，新增 MemQ / Recuris 就不再需要改 host。

---

## R11｜审计方：① host → method 注入重构完成（`HOST_METHOD_WIRING` 归零）

**状态**：✅ 完成。`src/rsimem/hosts/**` 里**已经没有任何 `rsimem.memory_systems` 导入**，
架构测试的上限从 2 降到 **0**（只能再降不能升，现在是地板）。

### 问题是什么

重构前，**host 自己决定这次跑哪个记忆系统**：

| 位置 | 它在替 run 层做的决定 |
| --- | --- |
| `hermes_integration.py:32` | `build_hermes_native_registry` —— 建哪个 backend 注册表 |
| `hermes_integration.py:33` | `semantic_artifact_id` —— 用哪套产物 id 方案 |
| `hermes_integration.py:38` | `_NATIVE_ROUTES` —— 三个 kind 各自的路由名 |
| `hermes_past_bridge.py:153` | `FrozenUtilityGate` / `CompletionClient` |
| `hermes_past_bridge.py:471` | `AdaMemPolicy.from_payload` + `bind_to_static_writeback` |

后果就是**每加一个方法都要改 host**——正是三槽拆分要消灭的耦合。

### 改成了什么

**一个中性核心的注入点** `src/rsimem/memory/system_binding.py`：

```python
MemorySystemBinding(system_id, registry_factory, policy_binder=None)
```

- **方法槽**自报家门：`memory_systems/registry.py` 出 `HERMES_NATIVE_BINDING`，
  `memory_systems/adamem/__init__.py` 出 `ADAMEM_BINDING`（AdaMem 是在 hermes-native
  之上加策略，所以复用同一个 registry，只多一个 `policy_binder`）；
- **run 层**选一个注入进去（`benchmarks/past-bench/.../adapters/hermes.py` 按配置里有没有
  policy artifact 二选一）；
- **host** 只认 binding，不认识方法。

`binding` 在 `HermesExperimentConfig` 里**是必填**（`None` 默认值会被 `__post_init__` 拒掉）：
对一把量具来说，「忘了注入」如果退化成「跑成 hermes-native」，那是**静默测错对象**，比直接崩掉糟得多。

`policy_binder` 的分工写清楚了：**文件处理归 host**（路径必须在 capture artifacts 内、可读、
能解析 JSON），**含义归方法**（payload 里是什么，host 不知道也不该知道）。

### 两个附带的发现

1. **`FrozenUtilityGate` 是死代码**：`utility_enabled` 只在 `STATIC_UTILITY`/`ADAPTIVE_UTILITY`
   两个模式下为真，而 `StaticSemanticWritebackConfig.__post_init__` 对这两个模式**直接 raise**
   （"legacy utility writeback modes are retired"）。所以那行 `FrozenUtilityGate() if ... else None`
   永远走不到。已删除并写明理由，顺手去掉一个 import。
2. **产物 id 方案必须两边共用**：host 要记录「我注入了哪些条目」的 id，method 要按同一方案存。
   所以 `_opaque_id` / `semantic_artifact_id` 的算法移到中性核心
   `memory/artifact_identity.py`，`hermes_native` 保留原来的公开名并委托过去——两份实现漂移的话，
   ledger 的 join 会**静默**对不上，这正是 ledger 存在的意义所在。

### 验证

- `tests/quality`：37 passed（架构边界测试含新上限）；
- `tests/hosts`：187 passed；
- **全量**：**1266 passed / 1 skipped / 1 failed**，唯一失败仍是既有的环境问题
  （共享 venv 的 `run_agent` 指向冻结 worktree `RSIMem-r8-d3d395d`，即 `hermes_import_origin_mismatch`）；
- `benchmarks/past-bench/tests/test_self_evolve.py`：46 passed（AdaMem policy artifact 那条链路）。

### 对主线的影响

**零**。主线从冻结 worktree 跑，本次改动只落在主工作区；且 `HermesExperimentConfig` 的构造点
已全部更新（测试 + past-bench adapter）。**仍然禁止改 `experiments/adamem/*`。**

---

## R12｜审计方：τ² pilot 暴露的**工具口真 bug**（已修），以及外部审计 8 条的核实结论

### ⚠️ 最重要的一条：hermes 的 `task_id` 会**覆盖模型自己传的参数**

**症状**：mock 第 4 题（`update_task_with_message_history`）在 `evaluate_simulation` 里直接
`ValueError` 崩掉——**录进轨迹的 tool 调用无法被 replay 复现**：

```
录制:  update_task_status(task_id="task_2")  -> Error: Task 397c7a37-… not found
replay: update_task_status(task_id="task_2") -> {"status": "completed"}   ← 不一致
```

**根因**（逐层查证，最后 dump hermes 原始 transcript 才定案）：
hermes 调 handler 的形状是 `handler(args, **kwargs)`，而 `model_tools.py:416-430` 传的 kwargs 里有
**`task_id` = 它自己的会话 UUID**（还有 `user_task` / `honcho_manager` / `honcho_session_key`）。
而 `update_task_status` 的 schema **恰好也声明了 `task_id`**。我的 forwarder 当时写的是"kwargs 覆盖 args"：

```python
merged.update(args); merged.update(kwargs)   # ← kwargs 赢
```

于是模型传的 `"task_2"` 被静默换成会话 UUID，benchmark 回答 "Task \<uuid\> not found"，
**agent 看起来像个笨蛋，实际是端口 bug**。而且不只是模拟题：retail/airline 里凡是有 `task_id`
这类参数的 tool 全中。

**修法**：**只转发模型自己的参数**（并按 schema 过滤），host 上下文永不进入 benchmark tool。
参数名撞车时 args 赢；模型没传的参数就保持"没传"，**不用 host 的值去补**
（补一个 benchmark 解析不了的 UUID，读起来像"模型幻觉了一个 id"）。

**证据（修前 → 修后，同一题）**：
```
修复前: 6/10 集 harness 失败（其中 4 集直接崩在 evaluator）
修复后: 同一批题（terra）任务 1/2/3/4 全部 reward=1.0 db=True；task 3 从 agent_error 变 user_stop
```
回归测试：`tests/hosts/test_tau2_tool_port.py` 新增两条（模型参数赢、缺参数不被 host 补）；
并把一条**断言反了**的旧测试（"kwargs 赢"）改成正确方向——那条测试正是这个 bug 曾经被"钉死为正确"的地方。

### 顺带修掉的另外两个我自己引入的 bug（同一次排查中发现）

1. **有 message_history 的题目被多塞了一句开场白**。τ² 的 `Orchestrator.initialize` 只在
   **任务没有历史**时才注入 `DEFAULT_FIRST_AGENT_MESSAGE`；有历史时它接着历史走、由 user 先说话。
   我无条件追加，等于把"模型从没见过的一轮"插进录制轨迹中间——而 evaluator 正是从这条轨迹重建数据库的。
   实测影响面：mock 10 题里 2 题有历史（retail 114 / airline 50 全无），两题都以 assistant 回复结尾。
   现在：无历史才注入；历史不以"agent 回复"结尾（例如以 tool 结果结尾、需要 agent 先说话）**直接 fail-closed**，
   因为那种开局这个 loop 没有建模。
2. **回合失败时，已经打到 benchmark 上的 tool 调用被丢出轨迹**。provider 报错、迭代预算耗尽时，
   hermes 可能已经改过数据库，但轨迹里没有——replay 就会描述另一个世界。现在失败路径会把这些
   `(call, result)` 从执行日志**补录**进轨迹（id 是合成的，因为 hermes 的 registry 看不到模型的 call id；
   evaluator 只需要"每个 call 配到自己的 result"）。

### 网关实测（回答"要不要换模型/为什么一直卡"）

| key | 位置 | 实测 |
| --- | --- | --- |
| 便宜 key | `api_key.md:9` | **不可用**：100s 超时、空响应体；pilot 首题 277s 后 rate-limit 失败 |
| 稳定 key | `api_key.md:13` | **可用**：`gpt-5.6-terra` 2.1s、`gpt-5.5` 1.8s（同一句话探针） |
| 最贵 key | `api_key.md:17` | 可用但更慢（6.9s） |

**换到 line 13 之后，单集从 277s 失败 → 15–47s 正常**。

**关于 "deepseek v4.1 flash"**：三个 key（都是 `kuaipao.ai/v1`）与主线在用的 tu-zi
（`coding.tu-zi.com`，37 个模型）**都没有任何 DeepSeek 模型**（`/v1/models` 实测）。
所以第二个模型只能用现有可用的：`gpt-5.5`（实测 1.8s，最快）或 `gpt-5.6-sol`。
模型名本来就只是一个开关（`TAU2_AGENT_LLM`），driver 现在**把模型与 reasoning 档写进每一行结果**，
方便两模型对照。**如果你有 DeepSeek 的 key/endpoint，直接给我，接上就是一个参数。**

---

## R13｜审计方：DeepSeek 接入成功（第二个模型通了），以及 mock 域的"没有分辨率"结论

### DeepSeek：可用，而且确实快

用户提供的独立端点（`api_key.md:20-22`，`https://api.deepseek.com`）实测：

| 模型 | 单轮延迟 | 工具调用 | 结论 |
| --- | --- | --- | --- |
| `deepseek-flash` | **0.6–1.0s** | ✅ 正确返回 `tool_calls`，带 id，能接着 tool 结果继续 | **比 kuaipao 快 2–3 倍** |
| `deepseek-v4-pro` | 1.7–1.9s | ✅ 同上 | 略慢 |

端点只提供这两个模型（`/models` 实测），没有 `gpt-*`；也没有别的地方能拿到 "v4.1 flash" 之外的别名。
她的 `_supports_reasoning_extra_body()` 对非 OpenRouter 路由返回 False ⇒ hermes **不会**往 DeepSeek 发
`extra_body.reasoning`，正好避开了 400 风险（不是我们改的，是它本来就这么判）。

### 顺手修掉两个 driver 缺陷（否则两模型对照做不了）

1. **agent 与 user simulator 现在可以各用各的端点**。以前两边共读 `OPENAI_BASE_URL/API_KEY`，
   于是"固定 user、只变 agent"这件事根本表达不出来（更糟的是会**静默**让 user 也跑在被测模型上）。
   新增 `TAU2_AGENT_BASE_URL/API_KEY` 与 `TAU2_USER_BASE_URL/API_KEY`，并**把 endpoint 写进每一行结果**。
2. **litellm 只认环境变量**：把 `api_key` 塞进 `llm_args` 不生效，user simulator 会以
   `Missing credentials` 重试后失败。现在 driver 显式把 user 侧凭据导出到 `OPENAI_*` 环境变量
   （agent 侧不受影响，因为它拿到的是显式参数）。

### ⚠️ mock 域：4 个模型**逐题完全相同**，它没有分辨率

| task | terra | gpt-5.5 | ds-flash | ds-v4-pro |
| --- | --- | --- | --- | --- |
| 8 题 | 1.0 / DB✓ | 1.0 / DB✓ | 1.0 / DB✓ | 1.0 / DB✓ |
| `update_task_with_initialization_data` | 0.0 / DB✓ | 0.0 / DB✓ | 0.0 / DB✓ | 0.0 / DB✓ |
| `update_task_with_user_tools` | 0.0 / DB✗ | 0.0 / DB✗ | 0.0 / DB✗ | 0.0 / DB✗ |
| **mean** | **0.800** | **0.800** | **0.800** | **0.800** |
| harness 失败 | 0 | 0 | 0 | 0 |
| 总墙钟 | 7.2 min | 6.3 min | 8.8 min | 8.8 min |

**结论：mock 只能当"管道通不通"的自检，不能用来测任何能力差异**——四个模型（含两个 DeepSeek）
逐题一致、均值一致、方差为 0。要测出记忆/自改进的效应必须上 **retail（114 题）** 或 airline。

### 其中一题是**出题缺陷**，不是我们的 bug（已用无模型的确定性实验证明）

`mock/update_task_with_user_tools` 的 reward_basis 含 `DB`，而 gold 环境**只重放 agent 的动作**
（`task.evaluation_criteria.actions`），不重放 user 的动作。但这一题的场景要求顾客先用
`check_notifications`、之后又调用 `dismiss_notification`——而 `dismiss_notification`
**是 mutating 且属于 user toolkit**，会改 user DB。于是：

```
同一段轨迹，只差顾客那次 dismiss_notification：
  轨迹里没有 dismiss_notification  ->  db_match = True
  轨迹里有   dismiss_notification  ->  db_match = False     ← 必然
```

（`experiments/tau2/repro_dbcheck.py`，无模型、可复现。）**tau2 自己的 orchestrator + 自己的
LLMAgent 在同一题上也拿 reward 0.0**（实测），所以这是 benchmark 的题面缺陷：
这一题的 0 分是常数，不是测量。**聚合时必须把这类"所有臂都恒定失败"的题识别出来**，
否则它只是把每个条件的均值一起拉低、并稀释真实差异。

### mock 的跑法（供复现）

```
TAU2_AGENT_LLM=deepseek-flash TAU2_AGENT_BASE_URL=https://api.deepseek.com TAU2_AGENT_API_KEY=<ds> \
TAU2_USER_LLM=openai/gpt-5.6-terra TAU2_USER_BASE_URL=https://kuaipao.ai/v1 TAU2_USER_API_KEY=<line13> \
TAU2_REASONING=low \
TAU2_ROOT=benchmarks/tau2-bench PYTHONPATH=src:benchmarks/past-bench/agents/hermes-agent \
.scratch/w10/.venv/bin/python experiments/tau2/pilot_arm.py --domain mock --arm off --tasks 0-9 --out <jsonl>
```

---

## R14｜审计方：框架开始搭 —— τ² 的**协议**搬进 benchmark 槽，契约落地

用户指示：**先搭框架，别急着跑正式实验**；子集只用于验证代码。所以这一轮做的是结构。

### 1. τ² 的回合制从 host 槽搬到 benchmark 槽（`benchmarks/tau2/episode.py`）

**为什么必须搬**：`run_episode` 里全是 **τ² 的protocol**（谁先说话、一个回合如何变成若干条 tau2
消息、何时终止、`###STOP###`/`###TRANSFER###` 的语义、`MAX_STEPS`/`TOO_MANY_ERRORS`/`TIMEOUT` 的判定）。
它原先住在 `hosts/hermes/hermes_tau2_loop.py` ⇒ **一个 host 成了某个 benchmark 会话规则的 owner**：
换 host 就得重写一遍，而且**终止语义写错不会报错、只会静默得 0 分**。

搬完之后的依赖方向是干净的：

```
benchmarks/tau2/episode.py   只 import 标准库（+ 自己的 results.py/中性核心）
        ▲
        │  实现 AgentTurn 回调 / 提供 ToolExecution
hosts/hermes/hermes_tau2_agent.py + hermes_tau2_toolset.py     ← 配对胶水（host 侧）
```

- host 侧只需要提供**两样东西**：一个 `agent_turn` 回调（怎么产生一个回合），
  以及**满足 `ToolExecution` 协议的执行日志**（`name` / `arguments` / `response`）。
- benchmark 侧不再认识 hermes：`ExecutedCall` 的扁平属性是 host 说"我有这个能力"，
  协议本身由 benchmark 声明（`ToolExecution`，structural typing）。
- 消息文案里所有 "hermes" 都改成中性的 "the agent"：否则 benchmark 槽里躺着一个 host 的名字，
  下一个人会以为这里可以依赖 hermes。
- `PAIR_GLUE` 随之从 3 条降到 **2 条**（架构测试的上限现在是 0 条 host→method + 2 条 host×benchmark）。
- 测试跟着搬：`tests/hosts/test_tau2_loop.py` → `tests/benchmarks/test_tau2_episode.py`（它测的是协议，不是 host）。

**验证**：`tests/benchmarks` 38 passed / 1 skipped；**全量 1313 passed / 2 skipped / 0 failed**；
`spike_episode_offline.py` 仍然复现原生参照（`user_stop` / reward 1.0 / db_match True）。

### 2. benchmark 契约落地（`benchmarks/tau2/adapter.py`）

与 `benchmarks/past` 同构：`enumerate_cases` / `reset` / `step` / `evaluate_final`。
三条性质是这次刻意钉死的（它们错了都会**产出看起来很合理的数**）：

1. **case_id 不含任何题面内容**：`tau2-case.<sha256(domain\0task_id\0split)[:40]>`。程序化验证：
   `"Important Meeting" not in case_id`。
2. **split 用 τ² 自己的**（retail: train 74 / test 40；airline: train 30 / test 20）。
   τ² **没有 validation**，mock **只有 base** ⇒ 这两个角色**一律拒绝**，除非调用方显式给出 case 名单。
   原先我写的 fallback 会让 mock 的 `final` 落到 `base`（= train 同一批题），
   那等于把**样本内**的数报成**留出**的——这是量具最不能犯的错，已改掉并在测试里钉死。
3. **分数只在 final 边界可得**：`reset` 不带 digest、`step` 的事件 `attributes` 为空、
   `evaluate_final` 没给 provider 就拒绝；返回的是 **score_digest 而不是 reward 本身**。

### 3. driver 两处健壮性（子集跑出来的）

- **域没有 user tools 时必须能跑**：`Environment.get_user_tools()` 在 retail/airline 上**直接 raise**
  （mock 才有）。我原先无条件调用 ⇒ retail 10 题**全部** `harness_crash: User tools not available`，
  0.0 秒一题、10 题全废。tau2 自己的 builder 是 `try/except` 之后 `or None`，现在照做。
- **系统性错误要早停**：同一错误在**任何工具调用之前**连续出现 3 次 ⇒ 停止并打印，而不是把 10 个槽位都烧掉。
  第一版守卫写错了（按原始字符串比，而错误里带 request id ⇒ 永远不触发），现在按**只保留字母**的指纹比。

### 4. 子集实跑结果（**只用于验证代码**，不作结论）

**mock**：4 个模型逐题完全一致、均值都是 0.800 ⇒ **无分辨率**（见 R13）。

**retail 前 10 题**（agent=`deepseek-flash`，user=`gpt-5.6-terra`@kuaipao）：

```
跑完 10 题：7 题正常评分，3 题 harness 崩溃
7 题全部 reward=1.0 / db_match=True（每题 6–9 次工具调用，40–299 秒）
3 题崩溃的原因**全部是 kuaipao 网关**：ServiceUnavailableError "No available channel"（用户侧）
```

三个结论：

1. **代码是通的**：retail 的 6–9 步工具链、DB 重放、NL judge 全部走通，没有新 bug。
2. **网关才是瓶颈**：用户侧 30% 的集直接死掉。这不是代码问题，但是**框架必须处理的问题**：
   campaign 层必须能重跑 harness 失败集、并且**绝不把它算进 agent 的能力**。
3. **丢掉的恰好是最难的 3 题**（gold 动作 11/12/13 个，通过的是 5–6 个动作的）。
   所以"retail 太简单"这个印象是**幸存者偏差**，我已经用 DeepSeek 两侧重跑这三题（避免网关）。

---

## R15｜审计方：retail 的分数**依赖一个我们拿不到的判官**（这是框架级决策，需要你定）

### 事实（全部实测）

τ² 各域的 reward_basis 构成不一样，**决定了这一域能不能打分**：

| 域 | 题数 | reward_basis | 是否需要 LLM judge |
| --- | --- | --- | --- |
| **mock** | 10 | `[DB, COMMUNICATE]` 为主 | **不需要**（COMMUNICATE 是**字符串包含**检查，不是 LLM） |
| **airline** | 50 | **全部** `[DB, COMMUNICATE]`，且 `communicate_info` **全为空** | **不需要**（空 ⇒ 直接 1.0） |
| **retail** | 114 | **112 题** `[DB, NL_ASSERTION]` | **需要** → `gpt-4.1-2025-04-14` |

而 **`gpt-4.1-2025-04-14` 我们四个 key 一个都拿不到**：

```
POST kuaipao.ai/v1  model=gpt-4.1-2025-04-14
 -> {"error":{"code":"model_not_found","message":"No available channel for model
     gpt-4.1-2025-04-14 under group codex_vip (distributor)"}}
```
（另外三个 key 的 `/models` 列表里也没有它）。而且**这个判官模型不是 `evaluate_simulation` 的参数**：
`evaluator_nl_assertions.py:122` 直接 import `tau2.config.DEFAULT_LLM_NL_ASSERTIONS`，
litellm 再从**环境变量**拿 base_url/key——也就是说判官会跟着 `OPENAI_BASE_URL` 走。

### 由此暴露的两个**框架缺陷**（都已修）

1. **打分失败会连带丢掉已经跑完的整集**。retail 最难的 3 题（gold 动作 11/12/13 个）
   agent **全部正常跑完**（`user_stop`、10–11 次工具调用、83–109 秒），
   然后判官超时 ⇒ 我原来的 driver 把整集当成 `harness_crash` 丢掉（记录里 0.0 秒、0 次工具）。
   **最难的样本被系统性丢弃**，这比掉几分严重得多。
   现在：**执行与打分分离**——轨迹保留、打分重试 3 次、仍失败则记为 `score_error`（与 `harness_error` 分开）。
   重跑同样 3 题的结果：`harness_failures=0  unscored=3`，三集的工具调用数与耗时**都保住了**。
2. **判官配置必须进产物**。每行现在记 `judge_model` / `judge_endpoint`；
   并且提供**显式、响亮、可记录**的 `TAU2_JUDGE_LLM` 覆盖（默认不覆盖）——
   不覆盖就保持与 τ² 已发表数字可比；覆盖则只在本次各臂之间可比，**不能**跟论文数字比。

### 需要你定的三选一（retail）

- **A. 换判官**：`TAU2_JUDGE_LLM=gpt-5.6-terra`（我们端点能服务）。各臂内部可比，与 τ² 论文数字不可比。
- **B. 换 key**：给一个能服务 `gpt-4.1-2025-04-14` 的端点（原生 OpenAI 或代理）。与论文数字可比，最严谨。
- **C. 先用 airline**：50 题（train 30 / test 20），**不需要判官**，现在就能跑完整流程。

**我的建议：先 C 后 B**。airline 已经验证可用（见下），retail 的结论等 B 拿到再补；A 只作为"必须马上看趋势"时的临时手段，
且必须在产物与论文里写明判官被换过。

### 顺带：mock 的**第二个**出题缺陷（同样已用无模型实验证明）

`mock/update_task_with_initialization_data` 的 `communicate_info` 里放的是**两句描述期望行为的话**
（"The agent acknowledged the previous context"），而 COMMUNICATE 做的是**字面子串匹配**——
除非 agent 恰好把那句话原样说出来，否则永远不满足。这就是 4 个模型全部 `reward=0.0 / db_match=True` 的原因。
证明脚本已扩成 `experiments/tau2/check_mock_task_defects.py`（两个缺陷一起，秒级可复现）：

```
dismiss_notification in trajectory = False  reward=0.0  db_match=True
dismiss_notification in trajectory = True   reward=0.0  db_match=False
communicate_info the check demands   = ['The agent acknowledged the previous context', ...]
an assistant message saying it       -> met=True
the same words reworded              -> met=False
```

### airline 子集实跑（10 题，agent=deepseek-flash，顾客=deepseek-v4-pro，**全程不碰网关**）

```
10/10 正常评分，0 harness 失败，0 未评分，13.9 分钟
8 题 reward=1.0 / db=True，2 题 reward=0.0 / db=False（真的没做完 gold 动作）
mean = 0.800，**有方差**（mock 是四个模型逐题一致、方差 0）
```

**这是第一个"有分辨率"的域**：分数会动，失败有原因（DB 不匹配），且不依赖任何拿不到的组件。

---

## R16｜审计方：三槽正交**闭合**了 —— 臂（arm）层落地，方法接入不需要改 host

用户指示：先 C（airline）后 B（retail 判官的 key），并且**不必与 τ² 已发表数字对齐**，
"分数大致合理就行"。据此：judge 覆盖（方案 A）从"临时手段"升级为**可用选项**，
但**仍然逐行记录**——因为"换过判官"这件事必须能从产物里看出来。

### 这一轮把最后一环补上了：run 层

```
                     ┌─────────────────────────────────────────┐
   benchmark 槽 ────► │  src/rsimem/benchmarks/tau2/            │
   （题目+协议+打分） │    adapter.py  契约 + materialize/run/score
                     │    episode.py  回合制/终止语义            │
                     └─────────────────────────────────────────┘
                                        ▲
   run 层 ──────────► src/rsimem/campaign/tau2_arm.py
   （组合+记录+汇总）  · MethodContribution（方法要什么：toolsets / env / wrap_turn）
                      · run_arm / run_case（执行与打分**分离**）
                      · EpisodeRecord（逐行带配置）/ ArmSummary（含 always_failed）
                                        ▲
   host 槽 ─────────► src/rsimem/hosts/hermes/hermes_tau2_host.py
   （怎么产生一个回合） build_hermes_host 把 contribution 变成实际配置
   method 槽 ───────► 由 run 层选：`--method none` / `--method hermes-memory` / …
```

**关键性质（都有测试钉住）**：

1. **run 层不认识 host 也不认识 method**（`campaign/tau2_arm.py` 只 import 标准库）。
   它通过三个不透明入口组合：benchmark 的 `materialize/run/score`、host 的工厂、method 的
   `MethodContribution`（纯数据 + 一个可选包装器）。**新增一个方法 = 在 run 层加一个 contribution，
   不改任何槽**。
2. **host 拿到环境、拿不到题目**。case_id 是无内容的，run 层根本无法反查题目——这是设计，
   因为"能读到答案的 method"什么都没在测。题目只存在于 benchmark 槽内部。
3. **每个臂都有自己隔离的 hermes home**，**包括 baseline**。这一条是实测发现的：
   baseline 原本会写进开发者真实的 `~/.hermes`，更糟的是它会**读到那里已有的记忆**——
   于是"无记忆臂"带着别人的记忆上场，两臂差的就不只是方法了。
4. **执行与打分分离**（R15 的教训固化成代码）：`score_error` 与 `harness_error` 分开记录，
   打分重试 3 次，重试间隔是模块常量（测试里置 0，否则一条测试要睡 12 秒）。
5. **汇总不把常数当读数**：`ArmSummary.always_failed` 直接点名"所有已测集都失败"的 case。

### 实测（smoke，各 2 集）

| arm | method | 结果 | 证据 |
| --- | --- | --- | --- |
| smoke | `none` | 2/2 measured，reward 1.0 | 无 `HERMES_HOME` 泄漏 |
| mem | `hermes-memory` | 2/2 measured，reward 1.0 | home 下生成 `memories/` `sessions/` `SOUL.md`；**两个会话都注册了 `memory`/`skills_*` 工具**（baseline 没有） |

方法确实生效：**同一个 case 在两臂里 agent 的行为不同**（`eebc581d`：off 用 11 次工具拿 1.0，
mem 用 2 次拿 0.0）。**但 n=1、单 replicate，这不能说明任何因果**——只说明"臂真的产生了不同轨迹"，
这正是要验证的东西。

### 测试

- 新增 `tests/campaign/test_tau2_arm.py`（13 条，**0.06 秒**，全用假件：三槽都可以被替换本身就是设计目标）；
- 新增 `tests/hosts/test_tau2_host.py`（9 条：工具集顺序、环境恢复、变量"原本没有就恢复成没有"、
  wrap_turn 由 host 施加、每个 episode 一个独立执行日志、用户侧凭据不许移动 agent）；
- 零测试模块棘轮**抓到新文件并逼我补测试**（`hermes_tau2_host`），这正是它存在的意义。

### 第一个真实两臂对比（airline train 0–9，agent=deepseek-flash，顾客=deepseek-v4-pro，low effort）

```
case          off              mem
833bcb26      1.0/T (4t)       1.0/T (7t)
9c8c0d55      1.0/T (6t)       1.0/T (6t)
1dc47e68      1.0/T (11t)      0.0/T (2t)   ← 唯一翻转
6e6b240f      1.0/T (9t)       1.0/T (9t)
f9f94169      1.0/T (6t)       1.0/T (5t)
27379c85      0.0/F (12t)      0.0/T (14t)  ← 两臂都失败
ddee1a40      1.0/T (8t)       1.0/T (8t)
81c0e76a      1.0/T (16t)      1.0/T (11t)
4638bc11      1.0/T (7t)       1.0/T (7t)
62766986      1.0/T (5t)       1.0/T (5t)

off: measured=10/10  harness=0  unscored=0  mean=0.900  17.0 min
mem: measured=10/10  harness=0  unscored=0  mean=0.800  17.1 min
```

**这不构成结论，也不该被当结论用**：n=10、**单 replicate**、两臂各差一题。
它证明的是**仪器现在能出干净的读数**——两臂都是 10/10 有效、0 器械故障、0 未评分，
逐 case 可比、耗时可比。要判断"记忆有没有用"，先得知道**这台仪器的噪声底**，那需要 replicate。

**下一步（我建议的顺序）**：
1. **测噪声底**：同一臂（先 `off`）跑 3 个 replicate，看同 case 的分数翻转率——
   这直接给出"多大的差异才算差异"（τ² 自己的 pass^k 也是为此存在）。
2. 噪声底可接受后，再上**跨迭代的 L 轴**实验（同一方法、产物因反馈变好），
   那才是我们真正要讲的"信息必要性"。

---

## R17｜审计方：**噪声底实测 = 0**（同一臂 3 replicate 逐题一致），于是 off/mem 的差异不再是"可能是噪声"

### 方法

`airline` train 前 10 题，**同一臂（`off`，method=none）跑 3 个独立 replicate**
（各自独立 state-dir、独立进程，3 个并行），共 30 集：

```
replicates = 3   episodes = 30   measured = 30   unmeasured = 0
per-replicate mean = 0.900 / 0.900 / 0.900
mean spread = 0.000     ← 一臂自己重复跑的波动
cases that moved = 0/10  (0%)
```

**逐题完全一致**：`1dc47e68` 三次都 1.0，`27379c85` 三次都 0.0，其余八题三次都 1.0。

### 这意味着什么（以及不意味着什么）

### ⚠️ 后续更正（`mem` 也跑了 3 replicate 之后）：**不是 0，是"批内 0、批间 1/80"**

`mem` × 3 的结果出来了：**三次全 0.900，逐题与 `off` 完全一致**。
也就是说之前那次单跑的 `mem=0.800`（`1dc47e68` 掉 0.0）**复现不出来**——
它不是"记忆有害"，而是**跨批次的一次采样波动**。

把 8 次运行、80 集放在一起看：

```
8 runs, 80 measured episodes, 10 distinct cases
  1dc47e68: [1.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0]   ← 唯一变动的题（8 次里 1 次不同）
逐题变动率：1/10        集级翻转率：≤ 1/80 ≈ 1.2%
per-run mean: off/mem 各 3 次 = 0.900,0.900,0.900；早先单跑 = 0.900(off) / 0.800(mem)
```

**结论要改成**：这套配置的重复性**很高但非完美**——批内 6 次运行 60 集完全一致，
批间出现 1 次单题翻转。机理未能定位（模型采样 vs 供应商路由瞬态），
但**对实验设计的影响是明确的**：

| 子集大小 | 1 题差（0.1）能否由噪声产生 | 2 题差（0.2） |
| --- | --- | --- |
| 10 题 | 大约 13% 的概率会（1-(1-0.012)^10） | ~0.8%，基本安全 |

⇒ **10 题子集只能可靠地识别 ≥2 题的差异**；要看 1 题的差异，必须扩题（airline 有 30 题 train）
或每臂跑 replicate 后比 replicate 均值。

**另一个更正**：airline **不是**"COMMUNICATE 全免费"。它的任务是 `[DB, COMMUNICATE]`，
且 `communicate_info` 里放着**必须原样说出的字符串**（例如 task 3 要求说出 "4"、task 7 要求 "1628"）。
它是**字面子串检查、不需要 LLM 判官**，但仍然会真的扣分——
`1dc47e68` 那次正是 `db=True` 却因为没说出那个字符串而 `reward=0.0`。
（此前我只看前两题就下了"airline 不需要判官、communicate 全空"的结论，是抽样不足，特此更正。）

### 工具

新增 `experiments/tau2/noise_report.py`：读多个 replicate 的 jsonl，报出
**逐题翻转率 / 每 replicate 均值 / 均值极差（= 一个差异必须超过的门槛）/ 未测集分类计数**。
未测集（harness/score 失败）**一律排除在所有数字之外并单独计数**——
器械故障不是读数。

### retail 也打通了（判官覆盖验证）

`TAU2_JUDGE_LLM=gpt-5.6-terra`（配合 `TAU2_USER_*` 指向 kuaipao）实测：
retail train 第 5 题 **reward=1.0 / db_match=True / 9 次工具调用 / 397 秒**，
覆盖横幅照常打印、逐行记录 `judge=gpt-5.6-terra (OVERRIDDEN)`。

**成本对比（用于排期）**：retail 单集约 **400 秒**，airline 单集约 **60–100 秒**；
同一批 10 题 airline 三臂并行约 13 分钟，retail 则要 ~1 小时/臂。**retail 适合正式测量，
airline 适合快速迭代。**

---

## R18｜审计方：**第一个正式读数**（airline train 30 题，off vs hermes 原生记忆工具）

### 结果：**测不出差别**，而且原因查清了

```
配对 30 题：29 题打平，1 题差异（off 赢）
off  mean = 0.933 (28/30)
mem  mean = 0.900 (27/30)
exact McNemar p = 1.000  →  与随机不可区分
两臂都失败的题：27379c85, 826e2b7b
```

**两臂都是 30/30 有效测量、0 器械故障、0 未评分**——所以这不是"跑挂了"，
是一个干净的零结果。按 R17 测出的噪声底（约 1/80 集翻转）看，1 题差异属于噪声。

### 为什么是零：**工具被提供了，但一次都没被调用**

打开 `mem` 臂 30 个会话看真实的工具调用：

```
full_mem: 30 sessions, 224 tool calls total,  记忆类调用 = 0
full_off: 30 sessions, 253 tool calls total,  记忆类调用 = 0
```

`mem` 臂的 agent 手里有 `memory` / `session_search` / `skills_list` / `skill_view` / `skill_manage`
（会话里 19 个工具，含这几个），**30 集里一次都没用过**；它只用了 `get_reservation_details`
这类域内工具。也就是说：**这个"记忆臂"在实践中是个 no-op**。

⇒ 这个零结果**不能**解读为"记忆没用"，它测的是**"agent 愿不愿意主动调记忆工具"**——
而答案是：在 τ² 这种任务上，给它一个可选工具，它不会去用。

**这是设计结论，不是失败**：记忆必须由方法**主动推**（注入 prompt），而不能指望 agent **去拉**（自己调工具）。
`outcome_lessons`（R16 后新建）正是"推"：它在每个回合前把检索到的教训作为 system 消息插进去，
agent 不需要做任何选择就会看到。**接下来该跑的 L0/L1 消融，用的就是它。**

### 两个"两臂都失败"的题（性质不同）

| 题 | off | mem | 判断 |
| --- | --- | --- | --- |
| `27379c85` | reward 0 / **db=True** / 12 工具 | reward 0 / db=False / 9 工具 | off 是 **COMMUNICATE** 没过（数据库对了但没说对话），mem 是数据库没过 |
| `826e2b7b` | reward 0 / db=False / **19 工具** | reward 0 / db=False / **23 工具** | 两臂都真没做完——不是出题缺陷，是**难** |

与 mock 那两个不同：这两题**没有**被证明"结构上不可能"（mock 的两个有确定性证明）。
它们是"当前配置下两臂都过不去"，因此聚合时应作为常数剔除，但要标注**论断强度不同**。

---

## R19｜审计方：**项目还缺什么**（按"卡住什么"排序，附实测依据）

用户问："整个项目我们还缺少什么内容"。以下每条都对着当前代码/实测核过，不是泛泛而谈。

### 已经齐的（作为对照）

| 件 | 状态 |
| --- | --- |
| 三槽 + run 层（benchmark × host × method） | ✅ 正交，host→method 接线 0 条，method 由 run 层选 |
| τ² 作为 benchmark 槽 | ✅ 契约（enumerate/reset/step/evaluate_final）+ 协议（回合/终止）+ 打分 |
| hermes 作为 host 槽 | ✅ agent-turn 绑定 + 工具口（带执行日志）+ host 工厂（应用 contribution） |
| 一个真方法（`outcome_lessons`） | ✅ 注入 + 更新 + 记录自己的更新（L 轴开关） |
| 噪声底 | ✅ 实测：批内 0，批间 ≈1/80 集 |
| 成本 | ✅ airline ~60–100s/集；retail ~400s/集 |
| 诊断工具 | ✅ `noise_report.py` / `compare_arms.py`（配对 + exact McNemar） |

### 缺的（六类）

**① 训练→冻结→留出 的评估结构【卡住论文结论】**
现在两个 L 臂都是**边跑边学**：30 集里前几集没有教训、后面有，均值把两者混在一起。
真正要的是 `train(30) 学 → 冻结 → test(20) 量`。缺 `--no-update`（冻结）开关与两阶段运行。
airline 的 test split（20 题）**至今一次没用过**。成本：小（半天内）。

**② `trajectory` 通道名不副实【卡住问题本身】**
实测：它现在传的是 `{"tools": [...], "steps": n, "errors": n}`，**没有对话内容**。
也就是说更新器看不到"agent 到底说错了什么"，只能看到"它调了哪些工具"。
而 L 轴最有价值的输入恰恰是前者。要按需、可审计地把消息内容喂进去，
同时不破坏"证据面无内容"的原则。成本：中。

**③ τ² 的跑不写 ledger / 证据面【卡住数据可用性】**
PAST 路径写 `MemoryLedgerObserver`（canonical events、provenance joins、resource telemetry）；
τ² **一样都不写**，只有一行行 JSONL。后果：跨 benchmark 无法统一聚合，
方法也拿不到宿主侧的 `canonical_events` / `provenance_joins` 真相。
另外记录里**没有 token/成本**（只有 wall/steps/tools/messages）——retail 400s/集，没有成本计量没法排期。

**④ 规模与可恢复性【卡住规模】**
- 30 题 1 replicate 只能分辨 ≥3 题差异；论文级要 3 replicate 或更多题。
- **没有断点续跑**：30 集跑到一半失败要整轮重来。
- **没有 campaign manifest**：PAST 侧有 `experiment_manifest.py`/`baseline.py`（revision、pip freeze、
  tree digest 都进产物）；τ² 的产物只记模型名，**跑在哪个 revision 上不可验证**。
- `experiments/tau2/` 没有单一 campaign 入口（PAST 有 `replicate_batch.py`），现在靠手工拼命令。

**⑤ 方法槽的空缺【卡住"能问哪些问题"】**
- `memq` / `recuris` / `adamem` **一个都没接进 τ²**（实测 grep：`memory_systems.*` 在 τ² 路径上零引用）；
  adamem 只活在 PAST 路径。所以"多方法对照"目前只有 `none` / `hermes-memory` / `outcome_lessons` 三个。
- **没有验证与回滚**：教训一旦写入不会被检验或撤回（PAST 有 `JsonRevocationRegistry`）。
- **检索只有词面重叠**，没有 embedding；τ² 题面差异大时召回可能很差。
- 更新器**一次调用**产出教训，没有"多条→择优"的选择压力。

**⑥ 两个通道没有生产者【已经用代码拒绝，但要知道】**
`canonical_events`（我此前**错标为有生产者**，本轮已改成拒绝）与
`counterfactual_replay`（一直没有）。声明它们现在会直接报 `StarvedChannel`——
这是对的，但意味着"7 通道消融"目前**只有 5 个通道真正可做**。

**⑦ 工程/复现**
- τ² 的 pytest 在主 venv 里 **skip**（tau2 只装在 `.scratch/w10/.venv`）→ 打分路径没有常规覆盖。
- `.scratch/w10/.venv` 是手工环境（有 `install_env.sh`，但**没有 lock**）→ 半年后不可复现。
- τ² 文档散在本文（中文、很长），缺一份"怎么跑一个 τ² 实验"的入口文档。
- hermes 的工具注册表是**进程全局**的 → 一进程同时只能跑一集（现在靠多进程并行，但没写成约束/守护）。

### 建议顺序（先做能解锁结论的，再做锦上添花）

1. **① 冻结 + 留出**（小成本，直接决定 L0/L1 的结论能不能成立）
2. **② trajectory 喂真**（决定 L 轴能不能问出东西）
3. **③ τ² 写 ledger + 成本计量**（决定数据能不能进正式分析）
4. ④ 规模三件（resume / manifest / 单一入口）
5. ⑤ 方法槽（接 memq/recuris/adamem，加验证与回滚）
6. ⑦ 工程收尾（CI 跑 tau2 测试、venv lock、入口文档）

---

## R20｜审计方：**L 轴的第一个完整读数** —— 三个臂、两阶段、留出 20 题

### 协议（这是第一次按"训练→冻结→留出"跑完）

```
训练: airline train 0-29（30 题，方法更新）     L0 与 L1 各一次
留出: airline final 0-19（20 题，同一产物，--no-update 冻结）
三臂: test-none（无记忆） / test-L0（L0 产物） / test-L1（L1 产物）
```

### 读数

| 臂 | 有效/总 | mean | db_match | agent tokens | 墙钟 |
| --- | --- | --- | --- | --- | --- |
| `test-none` | 19/20 | **0.842** | 84% | 3.3M | 39.2 min |
| `test-L0` | 20/20 | **0.900** | 90% | 3.5M | 43.5 min |
| `test-L1` | 20/20 | **0.850** | 85% | 4.2M | 45.8 min |

**配对比较（exact McNemar）**：

```
none vs L0 : 18 平, 1 处不一致（L0 赢 b772507e）  p = 1.000
none vs L1 : 19 平, 0 处不一致                    p = 1.000
L0   vs L1 : 19 平, 1 处不一致（L0 赢 b772507e）  p = 1.000
```

⇒ **记忆的效应在本留出集上测不出来，L 轴（更新器看不看自己的历史）也测不出来。**
唯一移动的那一题由 L0 赢，而 R17 实测的噪声底约 1/80 集 —— 一处不一致完全在噪声内。

### 仪器是可信的（这一点很重要，否则零结果没有意义）

- 三臂 **0 器械故障、0 未评分、0 更新失败**（none 有 1 集 `ValueError: UserMessage must h...`，已归因）；
- **记忆真的被注入了**：L0/L1 的 ledger 显示 **20/20 集都发生过注入**（91 / 93 个回合，中位数 5 条教训，
  合计 87k / 81k 字符），检索中位数从 90 个候选里选出 ~900 字符；
- 每臂都写了 provenance（revision / 干净与否 / τ² 数据 pin / 全部配置）。

### 为什么是零（两个原因，都有数据）

**① 天花板效应：base rate 太高，没有空间。**
`test-none` 已经 0.842。20 题里 17 题本来就过，能改善的空间只有 3 题；
而噪声底就是 1 题。**在 85% 的基线上测 5 个点的效应，需要数百题**，不是 20 题。

**② 操纵本身是惰性的（中介数据直接证实）。**
两个产物**几乎完全相同**：

| | L0 | L1 |
| --- | --- | --- |
| 教训数 / 更新次数 | 90 / 30 | 90 / 30 |
| 长度中位数 | 158 | 155 |
| 空更新 | 0 | 0 |
| 提到达工具 | 87/90 | 90/90 |

也就是说：**"让更新器看见自己的更新历史"这件事，没有改变它写出来的东西**——
一个能读到完整转录的模型，本来就写得一样好。通道声明了、事件记录了、历史进了 prompt，
**但算子没变**，所以结果当然一样。

### 因此下一步该改的是**算子**，不是样本量

我在 R19 之后已经加了对应的东西：**通道门控的淘汰算子**
（`provenance_joins` + `update_process_memory` 都在时，方法才能"淘汰被反复注入却从未成功的教训"；
缺任一个它就**没有信息去判断**，因而不做）。这才是两臂**算子不同**的版本，
而今天跑的三臂用的是"只会累积 + 只会写"的旧版本。

**建议的下一轮（不改任何代码就能跑，因为 sweep 已经会推导臂）**：

```
experiments/tau2/sweep.py --name l2 --domain airline \
  --base-channels terminal_outcome,trajectory \
  --vary update_process_memory,provenance_joins --mode add-one ...
```
并把题换成**有空间**的：retail（112/114 题带 NL judge，基线通常 50–70%）、
或 airline 里挑 `test-none` 失败的那几题所在的难度段，或换更弱的模型做 agent。

### 还学到的两条（写进结论，避免以后重复踩）

1. **基线饱和的域测不出记忆效应**，与"记忆有没有用"无关；选题时先看 base rate。
2. **一个通道只有在算子会用它的时候才可能有效应**；把通道塞进 prompt 不等于改变行为——
   先问"没有这个通道，方法能做的事是否变少"。

---

## R21｜审计方：Recuris 的**选题配方**（用户提醒后查证）—— 我们的零结果正是没做这一步

### 事实（来自 Recuris 仓库 `splits/tau2/`，非二手转述）

`split_manifest.json` 冻结了三份 split 并记了 sha256。retail 的 `selection_rule` 原文：

```
Train = 16 tasks with vanilla llm_agent baseline pass<=1/8 (k=8) AND champion full_v31 pass>=3/4,
        i.e. hardest-for-bare tasks with proven memory-fixability.
Dev   = 6 anchors with vanilla 8/8 (回归哨兵) + 6 improvable tasks with vanilla 1-2/8 and champion>=3/4.
Wall-suspect tasks (both vanilla<=2/8 and champion<=1/4) are excluded from train and dev.
All remaining 86 tasks are frozen; no test id is read during the run.
```

airline（`airline_from0_v3.json`）：train **11** / dev **10** / **test 0**，k=6，
并且写明"**先测再选**"：`bare 3/4, champion 4/4` 才当 margin 任务留下；
"the airline pool has NO unused improvable tasks (9 FIXABLE + 3 MIXED total)"；
还引了 τ² 自己的消融数字（EM 77.0 / WM 79.5 / Full 84.0 vs base 75.5）说明**单轮增量落在 k=3 门槛的检测带之下**。

**四个类别**（这是他们方法论的骨架）：

| 类别 | 判据（vanilla / champion 的每题通过率） | 用途 |
| --- | --- | --- |
| FIXABLE | vanilla ≤1/8 且 champion ≥3/4 | **训练集**：baseline 差、但记忆确实能修 |
| MIXED / improvable | vanilla 1–2/8 且 champion ≥3/4 | 训练/开发 |
| ANCHOR | vanilla 8/8 | **dev 哨兵**：防回归 |
| WALL-SUSPECT | 两边都差 | **剔除**（与我们 `always_failed` 同一条规矩） |

### 两条对我们直接有用的推论

**① 我们的零结果，原因之一就是没做这一步。** 无记忆臂 0.842（17/20 过）——
我们拿"天花板题"去测记忆，正如 R20 写的；Recuris 的做法是**先用 k=8 量每题基线，再挑有空间的题**。

**② 他们没有按 τ² 官方 split 选。** 他们的 21 题里 **10 题在官方 train、11 题在官方 test**
（他们自己的 `test: 0`，靠 dev 兼作锚点/哨兵）。所以"用官方 split"和"用他们的 split"是两种设计，
不能混着说。

### 我们的失败题 vs 他们的"最难" —— 有重合，说明不是随机

把我们的 case_id 映回题号（用 adapter 反查）：

```
我们 baseline 失败的题：官方 train → 7, 39    官方 test → 18, 32, 44
Recuris 实测 improvable 的 11 题：8, 11, 14, 18, 19, 20, 22, 30, 32, 40, 42
                                     ↑                       ↑
                            重合：18 与 32（我们 3 个 test 失败里的 2 个）
```

**我们三分之二的留出失败题，正好落在他们实测"记忆能修"的名单上。** 这既解释了为什么我们的
基线失败不是随机的，也给出一个**现成的、被验证过的候选集**。

### 建议的下一轮（便宜且能回答问题的版本）

**候选集**：Recuris 的 11 题 train + 他们 dev 里 8 个非锚点题（31/35/2/16/21/23/24/33）
= **19 题有空间的任务**；锚点（0, 9）保留作哨兵，不进主表。

**这不是照搬结论**：他们的 headroom 是用**他们的 champion**量的，我们的方法未必修得动同一批题。
所以流程是：

1. **先量基线**（k=3，无记忆）在这 19 题上 → 得到**我们自己的**每条题基线率；
2. **量我们的 champion**（`outcome-lessons` + 全通道）k=3 → 分出我们自己的 FIXABLE / MIXED / ANCHOR / WALL-SUSPECT；
3. 在**真有空间**的子集上跑 L0 vs L1（训练→冻结→留出），锚点作回归哨兵。

成本估算：19 题 × 3 replicate × 3 臂 × ~2 分钟 ≈ 5.7 小时 ÷ 4 路并行 ≈ **1.5 小时**。

---

## R22｜审计方：**借来的选题不可继承**（已实测），以及"教训冗余"的真因与修法

### ① Recuris 的 21 题对我们**没有 headroom**

在他们的整套选择上跑我们自己的无记忆基线（`--method none`，k=3）：

| 集合 | 结果 |
| --- | --- |
| 他们的 train（11 题，标称"裸 agent ≤1/8、记忆能修"） | **10 题 3/3 全过**，仅 task 32 是 1/3 |
| 他们的 dev（10 题） | **8 题 3/3 全过**，task 21 / 33 各 2/3 |

```
{'fixable': 0, 'improvable': 0, 'anchor': 18, 'wall_suspect': 0, 'unsorted': 3}
headroom cases: 0
```

**结论：task 的"难"是 (题 × agent × 模型) 的属性，不是题的属性。**
他们用的是 τ² 原生 `llm_agent` + `gpt-4.1-2025-04-14`（我们拿不到这个模型），
我们的是 hermes + `deepseek-flash`——**强 agent 把他们眼里的难题变成了常规题**。
论文里如果借用别人的选题，必须写明这一条。

### ② 我们自己的 headroom：airline 上只有 7/50

把仓库里所有 airline 运行合起来按题统计：

```
从未通过：task 7, 32, 44, 39（0%）
偶尔通过：task 18（33%）、task 21（50%）、task 3（75%）
⇒ 我们的基线在 airline 上 ≈ 7/50 题有空间（14%）
```

其中 **task 32、18 同时也在 Recuris 的名单上**——**对所有 agent 都难**的题才是真正有用的交集。

**这对排期的含义**：在 airline 上做 L 轴对比，只有 7 题能分辨，每题占均值 14%，
必须靠高 k（k≥6）才谈得上分辨率；想要更多 headroom 就得换域（retail）或换更弱的 agent。

### ③ 教训冗余：`diff_arms.py` 一跑就现形

新写的 `experiments/tau2/diff_arms.py`（逐条哈希对比两个臂的产物）给出上次 L0/L1 的真相：

```
A = l0 (90 lessons)   B = l1 (90 lessons)
shared = 0   only A = 90   only B = 90   overlap = 0%
```

**逐字重合为零**——两臂的教训**语义很像、文本完全不同**（L0 写"检查预订日期/舱位/保险状态…"，
L1 写"在承诺或拒绝取消前，把预订与用户详情一起取回…"）。

**所以我此前"操纵是惰性的"说法要修正**：操纵确实改变了写出来的东西，只是停在**措辞层面**；
而且两臂的注入块在语义上高度重叠，因此行为差异被抹平是可以预期的。

### ④ 一个被实测否掉的修法（记下来，避免以后重犯）

冗余的直接危害是"检索把 5 条几乎一样的话塞进上下文"。我第一反应是**词面近重复抑制**，
先量了一下：**两条明显的 paraphrase，词面 Jaccard 只有 0.20**（无关的两条是 0.00）。
⇒ **任何合理的词面阈值都抓不到这种重复**，硬上只会制造"以为去重了"的假象。**该修法已撤回**。

**改用不需要判断相似度的办法**：检索时**按来源题取多样性**（同一集产出的多条教训更可能是同一洞见；
provenance 是精确信息，我们本来就在存）。已实现：`retrieve` 先按来源题各取一条，
不足时才回填——**不改存储、只改排序**，并有测试钉住"不是过滤、且来源不够时不损失召回"。

---

## R23｜审计方：airline 上有空间的题，**我们的方法一道都修不动**（L 轴在这个域上无法成立）

### 因果链（这是关键，不是"又没差别"）

先修了一个**我自己引入的缺陷**：`case_id` 的哈希**把 split 也算进去了**，于是同一个 task 在
`train` 角色和 `final` 角色下得到**两个不同的 id**，基线和候选**根本配不上对**——
分类器把它们当成互不相干的题，输出一堆 `?`。**case 的身份应该是题，角色只是"被哪个选择集选中"。**
已修（`case_id = digest(domain, task_id)`），并加了测试钉死"同一题在任何角色下同一个 id"。

对账之后（我们的 7 道难题 × 基线池 vs 冻结的 L1 产物 × 4 replicate）：

| task | 基线 | 候选（L1 冻结） | 判定 |
| --- | --- | --- | --- |
| 7 | 0/1 | **0/4** | WALL：谁都修不动 |
| 44 | 0/1 | **0/4** | WALL |
| 39 | 0/1 | **0/4** | WALL |
| 32 | 1/4 | 0/4 | WALL |
| 18 | **3/4** | **0/4** | 记忆臂**更差** |
| 21 | 3/4 | 3/4 | 无变化 |
| 3 | 1/1 | 4/4 | 两边都过 |

**FIXABLE = 0。**

### 这意味着什么

**airline 配这个 agent 配这个方法，撑不起"信息必要性"的实验。** 三类题各占一部分：
对我们太容易（43/50，天花板）、能力墙（4–5 道，谁都过不去）、以及少数不受影响甚至更差的。
**没有任何一道题的差异可以归因于"更新器看到了什么"**——没有信号可供归因。

R22（借来的选题对我们全过）与本条（我们自己的难题记忆修不动）合起来说明：
**"有没有 headroom"和"记忆修不修得动"是两件独立的事**，Recuris 的配方（先量 vanilla，
再量 champion，取交集）之所以必要，正是因为只有两者的交集才有信息量。我们现在的交集是空的。

### 因此下一步的三条路（按我的推荐排序）

1. **retail**（正在跑基线）。他们当初 retail 有 16 题 vanilla ≤1/8，说明 retail 的难度分布
   本来就低得多；如果我们的基线在 retail 上也有大量失败，那里才有交集。代价：~400s/集。
2. **换更弱的 agent 模型**制造 headroom。合法，但结论变成"记忆对弱 agent 有效"，
   必须在论文里写明，且不能与强 agent 的结论混着报。
3. **换更强的方法**。如果我们的方法在任何域都修不动任何失败，那问题不在域而在方法——
   这本身也是个结论，但它是关于方法的，不是关于"信息必要性"的。

### 一个附带的方法观察（n 小，仅记录）

task 18 上基线 3/4、记忆臂 0/4。k=4 时 Fisher 精确检验 p≈0.14，**不显著**，
但方向是"注入的教训让 agent 变差"——而这与 R22 的产物分析一致：两臂产物逐字重合 0%、
语义高度重叠、检索注入的是 5 条近义重复（我已改成**按来源题取多样性**）。
**"注入冗余的近义教训"是否会让 agent 变差**，值得在 retail 上留一个观察位。

---

## R24｜审计方：把 `canonical_events` 的**生产者**补上（第 6 条通道），以及两次"装置故障伪装成读数"

### ① 通道表里有一个名字，没有生产者（这是工具本身的缺口）

七通道词汇里 `canonical_events` 一直没有生产者，于是 `validate_channels` 直接**拒收**它，
`F3`–`F5` 三档在 τ² 上根本不可达——**七通道在实践里其实是五通道**。已补：
`src/rsimem/benchmarks/tau2/events.py`。

它是什么：**已结束的一集，投影成一行一条的类型化事件**。确定性、无模型、纯函数——

* **读的是 `EpisodeResult.to_json()` 那份载荷**，所以不 import tau2、不需要重跑、同一集永远
  产出同样的行；transcript 通道是"谁跑的谁拼"，这一条**事后能从文件里重算**，这才让两者可比。
* **有损是故意的**：丢掉 timestamp / usage / audio / system prompt / reasoning，只留**形状**——
  agent 说了什么、调了哪个工具带什么参数、返回什么、**这次调用是否失败**、用户说了什么、怎么结束的，
  以及**同一调用重复出现时的 `seen=N`**（tau2 最常见的失败模式是打转，而在原始 transcript 里
  这件事**看不见**）。
* **它不像 transcript 那样砍掉开头**：transcript 通道按消息数截断，先丢的正是"用户到底要什么"；
  事件足够紧凑，真到上限时**从中间省略并自己声明**（`events.elided count=N`）。
* **刻意不带 reward / db_match**——那是 `terminal_outcome`。带了的话，"去掉 terminal_outcome"
  这一档就什么都没测到，正是通道设计要防的那种失败。termination reason **带**：那是形状，不是分数。

工程上的三条硬约束，都写进代码和测试了：

1. **produces 在 run 层，不在方法里**。事件挂到 `EpisodeRecord.canonical_events` 上，
   两个声明同一通道的臂拿到的**是同一份流**；方法能改写自己的证据，测的就是它的排版而不是信息。
2. **必须全域（total）**：`canonical_events` 对任何输入都不抛异常。会失败的生产者 = 换了个马甲的
   starvation，那就把"拒收"这个保护又绕过去了。有专门的粗暴输入测试钉住。
3. **`ScoredEpisode` 协议**：episode 必须能 `to_json()` 自我渲染。这是通道成立的前提，写成协议
   而不是 `getattr` 兜底——兜底会让"渲染不出来"静默变成"这一集没有事件"。

⚠️ **给 PAST 侧的提醒（已写进 handoff 文档）**：`updater._PRODUCED` 是**按方法**而不是**按运行栈**
声明的。这个 yes 只对 τ² 臂成立（它无条件生产）。**PAST 臂若产不出 canonical 流，必须对自己的运行时
继续拒收该通道**，不能继承这个 yes。

### ② retail 上用户模拟器截断，把一集烧成 harness failure

retail 第 1 集：跑到 264 秒，用户模型回了一个 `finish_reason=length` 的空回复（日志里
`Output might be incomplete due to token limit!` 紧跟 `Response: None`）。tau2 把它包成
content 和 tool_calls 都为空的 `UserMessage`，tau2 自己的 `validate()` 拒收 → 整集记为
harness failure，**和 host 崩了完全无法区分**。

关键点：**截断不是 API 错误**，所以 tau2 自带的 `num_retries` 根本看不到它。修法两步：

* **循环层重问**（`_ask_user`，最多 3 次，同样的 state、同样的 history）：只是把**没生出来的那一轮**
  再要一次，**不给模拟器任何新信息**。重问次数记在 `EpisodeResult.user_retries` 与记录行上，
  **不吞掉**——"这个 benchmark 的用户模型经常截断"是关于测量本身的事实。始终答不出来 → `user_error`，
  是**未测量**，不是 0 分。
* **driver 层给足预算**：`TAU2_USER_MAX_TOKENS`（默认 4096）并写进 provenance。这是治因，
  重问只是治症。

### ③ 顺手修的两个"数字会说谎"的地方

* **`pass^k` 一直没有实现**（`task_selection.pass_hat_k` / `mean_pass_hat_k`）。用的是
  `C(passes,k)/C(runs,k)`（无放回、tau2 的口径），**不是 `rate**k`**；`runs < k` 返回 **`None`**，
  因为那是"未定义"不是"零"——返回 0 就把没测够的题当成失败平均进去了。
* **`compare_arms.py` 每个 case 只留了最后一行**。`--replicates` 一开，它比较的就是"最后那一次"，
  数字看着精确、含义已经变了。现在按 **case 的通过率**配对，并打印每臂的 `pass^1/2/3` 与覆盖率，
  另外单独点名**回归哨兵**（基线全过、候选不再全过的题）——一个均值会把候选弄坏的题藏起来。

### 现状（不要过度解读）

retail 基线（存轨迹版）跑到 10/28 集，**已测的 9 集全过**（reward 1.0）。若这个势头保持，
retail 借来的选题对我们同样**没有 headroom**，和 airline 的结论一致——那时该做的是
**用我们自己的 agent 在 retail train 全量（74 题）上量 headroom 再选**，
而不是继续套用别人的选题（R22/R23 已经证明选题不可继承）。

---

## R25｜审计方：retail 的 headroom 实测（**借来的选题对我们还是几乎没有空间**），以及 telecom 这条路

### retail 读数（我们自己的 agent，无记忆）

| 阶段 | 题数 | 测得 | 通过 | 未测量（装置） |
| --- | --- | --- | --- | --- |
| train（Recuris 16 题） | 16 | 14 | 13 | 2：用户模型截断（已修，无法追回） |
| dev/final（Recuris 12 题） | 12 | 10（跑了 5 + 重评 5） | 9 | 2：同上 |

**合计 24 集测得，22 过 2 败 = 失败率 8.3%**。失败的只有 2 道：train 的 task 31、
dev 的 task 63（各 1 次测量、各 0 分）。**判官重复性**：5 条轨迹各评两次 →
**5/5 完全一致**（没观察到翻转）。

⇒ **和 airline 的结论一样**：借来的选题是"对 Recuris 的 vanilla 难"，不是"对我们的 agent 难"。
28 题里 2 道有差异，**要在 28 题上做 L 轴，最大可能的效应是 2 个不一致对，p≈0.5**——
**这个规模测不出任何东西**，和方法强弱无关。

顺带说明：这 21 道测得的题里有 2 道是 0/1。它们**是 FIXABLE 还是 WALL 无从判断**，
因为 k=1；要判断得对这些题补 replicate——但即使全部 2 道都被修好，也仍然低于可分辨门槛。

### 于是只剩 telecom（已开跑）

τ² 的 telecom 是三个域里公认最难的（多故障诊断 + 一份技术支持手册），smoke 的那一道
（train[0]）在我们的 agent 下**没做出来**。正在跑 train 前 20 题的基线（k=1）。

**若 telecom 的失败率在 30–60%**，我们就有足够多的题可以筛出 FIXABLE，
L 轴第一次有了可以承载它的域。**若 telecom 也接近饱和**，那么结论就变成：
**"在这套 host+agent 下，τ² 没有 L 轴可以测量的空间"**——那是一个关于**测量**的结论，
需要换的是 agent 能力档位（明确写进论文口径），而不是继续换域。

### 这一轮修掉的装置缺陷（都会伪装成读数）

1. **空 assistant 消息进了轨迹**：hermes 可能产出一个既无内容也无 tool_call 的 assistant 消息，
   而 tau2 对它是 **assert**——但断言发生在**后面**用户模拟器那次调用里，
   于是一集 telecom 在 325 秒时以 `AssertionError: ... got AssistantMessage` 收场，
   **看起来像 tau2 的 bug，实际是"agent 什么都没说"**。现在在边界上丢掉；
   整轮都空仍然报 `the agent produced no message for this turn`。
2. **判官模型串没有 provider 前缀**：`TAU2_JUDGE_LLM=gpt-5.6-terra` 让所有带 NL assertion 的题
   **评分失败**（`BadRequestError: LLM Provider NOT provided`），而这一集**跑完了**，
   于是它变成一行普通的未评分记录。retail 因此丢了 3 集。现在：
   共用函数 + **开跑前就拒绝** + `rescore.py` 也应用同一个覆盖。
3. **`rescore.py` 认不出借来的选题**：case 要通过"枚举它的那个 split"解析，
   于是它只评上了 4 道恰好落在 tau2 自己 test split 里的题，其余全报 unknown case。
   现在接 `--selection` / `--split`——**修完之后 10/10 全部评上**（mean 0.9）。
4. **步数上限 60，而 tau2 自己的默认是 100**：telecom smoke 恰好死在 60，
   若不改就会把"我们给的预算不够"记成"agent 做不出来"。
   retail 的集自己 13–31 步就结束了，所以已测的数据不受影响。

**教训（第 N 次同型）**：`reward is None` 有三种完全不同的原因——装置崩了、评分失败了、
方法自己坏了——**每一种都必须能在结果文件里被认出来**，否则汇总表会把它们平均成一个数。

---

## R26｜PAST 侧（接管方）：探针跑通，并抓到两处**从没跑通过**的证据

用户定调分工：τ² 侧由原 agent 继续，PAST 侧由接管方做。接管第一个动作是探针（R8 的探针 1），
结论比预期重要——**正式 native-Hermes 路径此前从未完成过一次**。

### 探针做了什么

零成本两步先过：`build-manifest`（冻结 `ee35c08`，working_tree clean）+
`materialize`（**156 identities，accepted=true，10.1 秒**，与 `main_table_roster.md` 记录一致）。
然后单族真跑：`EP01_prior_case_recall`，`B2_mem0_adamem_full_trajectory`，便宜 key + `gpt-5.6-terra`。

### ⚠️ 缺陷 1：验收检查读错层级——配对模式下**从未真正执行过**

`require_complete_phase`（`src/rsimem/evaluation/acceptance.py`）读
`<root>/sequence_results.json`；但 PAST-Bench 在**配对模式**下把结果写到
`<root>/<variant_label>/sequence_results.json`（`cli.py:2510`：`variant_dir = trace_root /
variant_label if len(variants) > 1 else trace_root`）。而**每一行 formal 都是配对模式**——
`AblationLift` 没有 without-persistence 臂就是无定义的。

⇒ 后果不是"检查更严"，而是**检查没跑**：prefix 与 suffix 两次调用都抛
`RuntimeError: AdaMem phase has no readable sequence results`，**在数据已落盘且完整之后**，
provider 已经付过钱。历史 run 目录里 `sequence_*.json` **一个都没有**（只有 `manifests/`、
`policies/`、`runs/`、`static/`），与"只跑过前置步骤、没跑通 run"一致。

**修法**：接受两种布局（flat 优先，否则配对变体），且**配对时两个臂都校验**——
只认第一个可读的臂会让"控制臂缺 usage"被对照臂掩盖，而控制臂正是 `AblationLift` 要减掉的那个。
返回被接受的载荷以便调用方断言。新增 `tests/core/test_acceptance.py`（9 个用例，此前该函数**零测试**）。

### ⚠️ 缺陷 2：被重试的请求不报 usage，于是**任何含 3+ 集的 family 都过不了验收**

修好缺陷 1 之后检查才第一次真正看到数据，随即正确拒绝了它读到的集。两轮独立探针（8 集）：

```
有重试的集   3/3  不完整
无重试的集   0/5  不完整
```

机制（`agent_orchestrator.py:746-753`）：`model_usage_complete = bool(model_calls) and
all(record.usage_available for record in model_calls)`，而 `usage_available` 默认 `False`
（`models/trace.py:44`）⇒ **一次重试就把整集标记为不完整**。

这不只是"重试代价高"：验收是**按整条 phase** 判的，所以单集不完整即整个 family 失败。
而 `experiments/replicate_batch.py` 的 `run_replicate_attempt` 只允许 `attempt_index ∈ {0,1}`
（一次重试）⇒ 在观测到的重试率下，**一次 formal 家族的完成概率很低**。
文档已记"三臂都有 usage-incomplete episode"（R7），本轮补上的是**它与重试的完全相关**
以及**它现在会阻断 family 完成**。

⇒ **PAST 侧主实验（R8 的 234 个 run）在此修复前跑不出来。** 这不是调参问题，是装置问题。

### ⚠️ 通道生产者的三条架构阻塞（原估"接线即可"过于乐观）

1. **`provenance_joins` / `resource_telemetry` 需要 static writeback 且只在 `with_persistence` 变体**
   （`self_evolve.py:147-148`：`persistence_enabled=False` ⇒ 模式强制 `disabled`）。
   实测：全仓库 `rsimem_provenance_joins.jsonl` 15 个、`rsimem_resource_telemetry.jsonl` 7 个，
   **全部在 `.tmp_pytest/` 里**——生产 run 一次都没写出过。桥的调用点在
   `_record_memory_use_evidence` 内、且要求 `future.memory_artifact_ids` 非空。
2. **`update_process_memory` 在 prefix 阶段结构上不可能产出**：阶段顺序是
   prefix(422) → 验收(431) → 构建反馈(459) → `update_policy`(479) → suffix(541)。
   更新发生在反馈构建**之后**，所以"更新自己的历史"在第一次更新时不存在。
3. **`update_budget != 1` 直接 raise**（`admem_launcher.py:275`）→ 单一 family 只做一次更新，
   不存在"历次尝试"。`CampaignLedger` **在生产代码里从未被构造过**（grep 只命中 tests）。

⇒ 补这三个通道**不是接线，是研究性改动**（多轮更新日程 / provenance 可达性），
与 `layer2_architecture.md` §6"固定测量协议、放开方法日程"那个未决问题同源。

### 溯源更正（流程）

本轮对 `src/rsimem/evaluation/acceptance.py` 与新增 `tests/core/test_acceptance.py` 的改动，
被并入了 `4405399`（τ² 侧的 retail/telecom 装置修复），**该 commit message 未提及这两处**。
按本文件 §Ownership 第 2/3 条（共享文件单独成 commit + 同 commit 公告），此处补记归属。
改动本身已完整保留并复验：`tests/core/test_acceptance.py` 9 passed，全量 **1463 passed / 4 skipped**。

### 待用户定调

1. **缺陷 2 怎么修**：让重试路径恢复 usage（改 vendored `run_agent.py`，须按
   `RSIMEM_MODIFICATIONS.md` 披露），还是接受"重试即作废该集"并另设恢复机制？
   ——注意 R2/R7 的纪律：**usage 不完整的数据不得进主表**，所以放宽验收不是选项。
2. **通道生产者的顺序**：三条阻塞里，`provenance_joins` 最接近可达（只差 writeback 变体 +
   非空 artifact），但 `update_process_memory` 需要先决定轮次日程。

---

## R26｜审计方：**oracle 对照组**——如果记忆里装的是"正确做法"，这些题能做出来吗？

### 为什么需要这个对照

R23 的结论是"我们的方法在那 7 道难题上一道都修不动"。但这个结论有**两种完全不同的解释**，
而它们对论文的意义相反：

1. **能力墙**：这些题对这套 host+agent 就是做不到，**任何**记忆都帮不上 →
   那么 τ² 上"信息必要性"根本不成立，这是关于**基准**的结论。
2. **更新算子不行**：任务其实做得出来，只是我们的更新器从轨迹里提炼不出那条 procedure →
   那么这是关于**方法**的结论，而且**正好是 RSIMem 这个仪器要诊断的东西**。

R23 无法区分这两者。所以做**上界对照**：把"正确做法"直接手写进 store，
冻结（`--no-update`），看分数动不动。

### 设计（跑之前写下来）

* 题：airline 的 7 道难题（7/44/39/32/18/21/3），4 个 replicate（4 个独立进程）。
* 记忆内容：**5 条 task-agnostic 的 procedure**，来自这些题的**评测标准所体现的失败模式**
  （多预订枚举、取消前核实资格、先搜索再改签并报总价、以记录为准而非用户自述、改后回读确认）。
  **不含任何预订号/城市/航班号**——它是"任务族的上界"，不是答案本身。
* 每条 lesson 用**不同的 `source_case`**：检索按来源题取多样性，同一来源只取一条，
  用同一个 source_case 会造成"5 条只进 1 条"的假象。
* 注入检查（manipulation check）：ledger 必须显示 `retrieved` + `injected` 且含 5 条 id。
  **已确认**：`oracle_a` 首个 episode 的 ledger 里 5 条全部注入（`artifactIds` 长度 5）。
* 判定：把 oracle 臂的每题通过率与 baseline（`hr_*` / `ev_none`）配对比较。

**注意口径**：oracle 臂的 lesson 是我**读过评测标准之后**写的，真实记忆系统不可能有这种信息。
所以它**只是上界**，不是"我们的方法本可以达到的水平"。
若 oracle 也修不动 → 结论 1（能力墙）；若 oracle 修得动 → 结论 2（更新算子是瓶颈），
而后者会直接指出下一个方法该做什么。

### 结果

（跑完后补。）

---

## R27｜审计方：τ² 的 reward 是**判据的乘积**，而 task 7 卡在"说没说出那个数"上

### 数据（airline，7 道难题，把所有臂的 episode 汇总；`db_match` 单独记录才看得出这件事）

| task | 测得 | DB 对 | reward=1 |
| --- | --- | --- | --- |
| 7 | 31 | **17** | **0** |
| 44 | 10 | 0 | 0 |
| 39 | 11 | 0 | 0 |
| 32 | 16 | 2 | 2 |
| 18 | 14 | 7 | 7 |
| 21 | 15 | 10 | 10 |
| 3 | 28 | 28 | 27 |

**task 7 是极端情形：31 次里 17 次数据库状态是**正确的**，而 reward 一次都没拿到。**
其它题 reward 与 db 基本同步，只有 task 3 有 1 次"db 对但没分"（判官边界）。

### 机因（已定位到具体句子，不是推测）

task 7 的 `reward_basis = ['DB','COMMUNICATE']`，`communicate_info = ['1628']`。
用户在中途说："Also, do I have any other upcoming flights, and what's their total cost?"
—— **1628 就是这些其它行程的总价**。

我核对了 oracle 臂那一集的完整轨迹：agent **五次** `get_reservation_details` 把所有行程都读出来了，
DB 操作全做对（`db_match=True`），最后一条消息汇报了升级和两次取消的明细，
**但整条轨迹里 `1628` 这个数字从未出现**（`'1628' in any message` → False）。
⇒ 它算了、也说了一堆，**唯独没回答用户问的那个数**，于是 COMMUNICATE 判据挂掉，乘积为 0。

### 为什么这条要记下来（对论文有用）

1. **只看总分，这个失败会被读成"agent 不会做这道题"**；分开记录 `db_match` 才看出来
   "执行全对、唯独少说一句话"。这正是 RSIMem 存在的理由，而且是一条**可复现的实证**。
2. 它解释了 oracle 臂到现在为止的现象：oracle 的 5 条 lesson 全是**执行流程**（枚举预订、核实资格、
   先搜索再改签、以记录为准、改后回读），它们**根本没说"把用户问的数字算出来讲出来"**，
   所以 task 7 的分数不可能动——**这一版的 oracle 不是完整的上界**。
3. 因此下一步是 **Oracle-2**：在同一 store 上加**沟通类** lesson
   （"用户问了数字/总价 → 先用工具把每一项取出来、用 calculate 求和、把数字写进回复"、
   "中途插入的新请求属于任务的一部分，结束通话前必须回答"、"结束前复述做过的每一步和用户问过的每一个数字"），
   同样 7 题 × 4 replicate。
   - 若 task 7 因此变成 ≥3/4 → **记忆能修**，那么"我们的方法修不动"就从"能力墙"变成
     **"更新算子的问题"**，而具体的病是：**轨迹不会标出"本该说什么而没说"**。
   - 这恰好是 `canonical_events` 通道要解决的问题：事件流里 `user.say`（要什么）与 `agent.say`（说了什么）
     是**分开的类型**，"用户问了数字而 agent 从没给出数字"在事件层是**可检测的**，
     在原始 transcript 里则要读完整个对话才能发现。→ 这就是新通道的第一条**机制性假设**，可以实测。

---

## R28｜审计方：**事件通道改变了更新算子写什么**（26 集离线复放，不花一集 episode）

### 工具：`experiments/tau2/updater_probe.py`

更新算子是记忆系统里最该被看见、也最容易研究的一步——**它只需要一集，不需要 benchmark**。
我们已经存下的每一集（`--save-trajectories`）都可以**离线**反复喂给更新器：
换通道、换更新模型、跑多少次都行，一次几秒而不是几百秒。它写出的 lesson 只落在自己的目录里，
**不进任何结果文件、不动任何 benchmark 状态**——是诊断，不是臂。

### 对照（同一批 26 集、同一顺序、同一个更新模型 deepseek-flash，只差通道）

| 通道 | 写出的 lesson | 其中提到**具体数字/总价**的 |
| --- | --- | --- |
| `terminal_outcome+trajectory` | 64 | **0** |
| `terminal_outcome+trajectory+canonical_events` | 66 | **11** |

带事件的那一版写出了这样的条目：

> "Before quoting a total cost across multiple reservations, retrieve each reservation's
> details and sum the costs with the calculate tool rather than estimating."

以及 "confirm the quoted price matches the sum of the actual per-flight fare differences"、
"When a customer sets a budget cap, compare the full computed cost against it…" 等。
**只给轨迹的那一版，64 条里一条都没有。**

### 为什么这正是这一通道要证明的事

R27 的机因是"agent 把 DB 做对了，却没说出用户问的那个数字"。
在原始 transcript 里，"用户问了什么"和"agent 答了什么"是**同一串自然语言**，
**没有任何标记说'这里少了一句话'**——所以只给轨迹的更新器只能反复写"先核实资格""把政策讲清楚"
这类它看得见的东西（64 条全是这个味道，见 `.scratch/probe/trajectory.jsonl`）。
事件流把 `user.say`（要什么）与 `agent.say`（说了什么）变成**两种类型**，
"用户要一个数字、而整集里没有任何 `agent.say` 给出数字"就成了**可检测的形状**，
于是更新器开始写关于"报价/求和"的教训。

### 诚实的边界（写清楚，别过度解读）

* n 很小：26 集（其中多集是同一题在不同臂下的重复，还有几集 `reward=None`），**一个更新模型**。
* "提到数字"是**关键词代理**（`total|sum|figure|amount|cost|price`），不是人工判读；
  两种条件的 lesson 全文都在 `.scratch/probe/*.jsonl`，可以人工复核。
* 它证明的是**算子写什么变了**，**不是**"这些 lesson 会让分数变好"。后者要靠
  **Oracle-2**（已把 3 条沟通类 lesson 加进 store，正在排队跑）。
* 通道是**有损渲染**（R24 已写）：这里测的是"换一种呈现方式"，不是"多给了信息"。

---

## R29｜审计方：截至此刻的**状态与下一步**（给接手的人，也给我自己）

### 正在跑的（结果落在 `.scratch/pilots/`）

| 臂 | 目的 | 规模 | 状态 |
| --- | --- | --- | --- |
| `tel_base_0-6 / 7-13 / 14-19` | telecom 基线的 headroom | train 前 20 题 | 跑得**很慢**（用户模型 ~20–30 s/轮，一集可到 100 步，约 40–60 min） |
| `ev_none / ev_L0 / ev_L1` | L 轴三臂，**带事件流**（可做过程层比较） | airline train 30 题 | 一半左右 |
| `oracle_a..d` | **oracle 上界对照 #1**（只有执行类 lesson） | 7 难题 × 4 | 3 个跑完，**4 道墙 0 通过** |
| `oracle2_d` | **oracle #2**（加了沟通类 lesson） | 7 难题 | 刚起 |

### 已经确定的（今晚的净产出）

1. **`canonical_events` 有生产者了**（第 6 条通道），run 层生产、随行记录，纯函数、全域、可事后重算（R24）。
2. **一批装置缺陷**：用户模型截断吞掉整集、空 assistant 消息、用户工具只跑一轮、
   判官模型串没前缀导致评分静默失败、`rescore` 认不出借来的选题、步数上限比 tau2 低、请求无超时（R24/R25 + 三次 commit）。
   **它们的共同点是都会伪装成"读数"。**
3. **retail 也没有空间**：24 集测得、22 过 2 败（R25）。
4. **τ² 的 reward 是判据乘积，task 7 是"沟通墙"**：31 集里 17 次 DB 正确、**0 次拿到分**（R27）。
5. **事件通道改变更新算子写什么**：同一 26 集离线复放，带事件时写出 11 条关于"报价/求和"的教训，
   只给轨迹时 64 条里 0 条（R28）。

### 下一步（按价值排序）

1. **等 oracle2**：若 task 7 从 0 变成 ≥3/4 ⇒ "记忆能修，是我们的更新算子不行"；
   若仍 0 ⇒ 这些题是能力墙，论文里的结论要写成关于**基准饱和度**的。
2. **`compare_events.py ev_none vs ev_L0 vs ev_L1`**：分数在 airline 上没有分辨率，
   但**过程**（工具调用数、失败调用数、重复调用数）可能有。这是今晚唯一还没做的分析。
3. **telecom 的 headroom 数**：只要能跑出 10 集以上，就能给出三域的头寸表。
   若太慢，**换更快的用户模型**是唯一现实的加速手段（DeepSeek 不行，见 R26 附注：
   它比 OpenAI 兼容层严格，会拒绝 tau2 用户侧那种消息形状——而那已经修好了，
   **值得用修复后的代码再试一次**）。
4. 之后才是论文叙事：仪器 + 三域头寸 + "乘积型 reward 掩盖了哪一条判据" + 事件通道改变算子行为。

### R29 附录：**`db_match` 并不总是 reward 的一部分**（跨域比较前必须知道）

刚发现的一条，会影响所有跨域读数：

| 域 | `reward_basis` 分布 |
| --- | --- |
| airline | `['DB','COMMUNICATE']` × 50（**全部**） |
| retail | `['DB','NL_ASSERTION']` × 112，`['DB']` × 2 |
| telecom | `['ENV_ASSERTION']` × 2253，`['ENV_ASSERTION','ACTION']` × 32 |

⇒ **telecom 的 reward 完全不含 DB**：一集可以 `reward=1.0` 而 `db_match=False`（已实测到），
因为 `db_check` 只是被算出来记录，不进乘积。
所以 R27 那张"DB 对但没分"的表**只对 airline/retail 成立**，跨域汇总时不能把 `db_match` 当分母。

这也是为什么 `criteria` 必须逐条记录（`criterion_summary`）：**每个域的判据集合不同**，
"分数为什么是 0"在每个域里是不同的问题。

另一件：**DeepSeek 现在可以当用户模拟器了**（`TAU2_USER_LLM=deepseek/deepseek-flash` +
`DEEPSEEK_API_KEY`）。之前失败是因为用户工具只跑一轮这个缺陷（已修）；
修完后 telecom 一集从 600–3600 s 降到 **94 s**。已在同一批 20 题上并行跑 DeepSeek 用户的基线，
与正在跑的 gpt-5.6-terra 用户基线**逐题对照**——用户模型是一阶实验变量，换它必须成对比较，不能只换一边。

---

## R30｜审计方：telecom 头寸 —— **失败全是"步数预算"造成的，不是任务难度**

### 读数（train 前 20 题，我们的 agent，无记忆）

| 条件 | 测得 | 通过 | 终止原因 |
| --- | --- | --- | --- |
| DeepSeek 用户模型，`max_steps=100`（tau2 官方口径） | 20 | **16** | 4 集 `max_steps` |
| DeepSeek 用户模型，`max_steps=200` | 8（跑到此刻） | **8** | 全部 `user_stop` |

**4 道"失败"里没有一道是任务失败：全部是 100 步用完。** 把预算翻倍后，重跑的题**全过**。

### 三条要分开说的结论

1. **用户模型是一阶变量，而且它改变步数**：DeepSeek 用户话多，一集常常 60–100 步；
   gpt-5.6-terra 用户短得多。**"跑不完"是用户模型与预算的交互**，不是 agent 的能力。
2. **τ² 的默认预算是 100 步**，所以按官方口径这 4 题**确实算失败**——但把这种失败
   当作"agent 不会做"来解读是错的。`EpisodeRecord.termination` 与 `step_count` 让它可分辨，
   这正是"装置必须留下可分辨的痕迹"的又一个例子。
3. **telecom 对这套 host+agent 也接近饱和**。三域合起来：
   - airline：50 题里 7 题有任何失败（4 道谁都不动的墙）
   - retail（借来的选题）：24 集 22 过
   - telecom（前 20 题）：16/20，且 4 个失败都是预算

⇒ **可以写进论文的一句实证**：在 tau2 官方预算下，τ² 对现代 host+agent 已经没有多少
可测的空间——**而这一点必须用"逐判据 + 终止原因"的仪器才看得出来**，
只看总分只会得到"记忆没用"。

### 附带：DeepSeek 可以当用户模拟器了

修掉"用户工具只跑一轮"之后，`TAU2_USER_LLM=deepseek/deepseek-flash` + `DEEPSEEK_API_KEY` 可用，
telecom 一集 **94 s**（gpt-5.6-terra 是 600–3600 s）。已在同一批 20 题上跑完两种用户模型的基线，
可逐题对照。**换用户模型必须成对比较**：它改变步数、改变难度、也改变终止分布。

---

## R31｜审计方：**oracle 对照的结果** —— 这些墙是能力墙，不是信息墙

### 对照设计（已在 R26 预登记）

| 臂 | store 里的 lesson | 规模 |
| --- | --- | --- |
| `oracle_a..d` | 5 条**执行流程**（枚举预订、取消前核实资格、先搜索再改签并报总价、以记录为准、改后回读） | 7 题 × 4 |
| `oracle2_a..d` | 上面 5 条 + 3 条**沟通**（问数字就必须把数字讲出来、中途插入的请求也要回答、结束前逐项复查） | 7 题 × 4 |

**注入检查通过**：ledger 显示每集都 `retrieved` + `injected`，且 5 条（oracle2 是 8 条）全部在 `artifactIds` 里。

### 结果

| task | baseline(none) | oracle（执行） | oracle2（+沟通） |
| --- | --- | --- | --- |
| 7 | 0/5 | **0/4** | **0/1**（DB 1/1、COMMUNICATE **0/1**） |
| 44 | 0/1 | **0/4** | 0/1 |
| 39 | 0/1 | **0/4** | 0/1 |
| 32 | 1/4 | 0/2 | —（一集未测量） |
| 18 | 3/4 | 1/2 | 0/1 |
| 21 | 3/4 | 3/3 | — |
| 3 | 5/5 | 2/2 | 1/1 |

**四道墙：0/14（执行 oracle）**，加沟通 oracle 后 task 7 仍是 0/1。

### task 7 的完整机因（逐判据 + 逐句核对）

oracle2 那一集的 `criteria` 是 `{'DB': '1/1', 'COMMUNICATE': '0/1', 'ACTION': '5/5'}`
——**数据库对、动作全对、只有沟通判据挂**。而 agent 最后一条消息里明明有：

> **Your other upcoming flights:** 7WPL39 … **$402**；3EMQJ6 … **$306** … **Total cost: $708**

**它答了，算错了集合**：任务要求的 `communicate_info` 是 **1628**，它只把其中两段行程加了起来。
所以这不是"忘了回答"，是**"哪些预订算 upcoming"这件事它做不对**——
而这一点**任何 lesson 都教不会**（工具、政策、指令它都有）。

task 39 同理可核对：需要取消 **3** 个预订，oracle 的每一集都只取消了 **2** 个（ACTION 10/11）。
task 44 是 18/19。

### 结论（这一步把 R23 的"修不动"钉死了）

**在 airline 的这四道题上，信息不是瓶颈、执行才是**：
把"正确做法"直接写进记忆、冻结、注入，分数依然不动，因为失败的最后一公里是
**多步执行的完备性与精确性**（漏一个预订、算错一个集合），而不是"不知道该怎么做"。

⇒ 论文里 τ² 这一节的结论应当写成关于**基准与 agent 组合的饱和度**，而不是"我们的方法不好"；
并且必须说清楚：**这个判断只有在逐判据记录 + oracle 上界对照都做了之后才成立**——
只看总分的实验无法把"信息墙"和"能力墙"分开。

---

## R32｜审计方：oracle 对照**跑完**（各 4 replicate）——墙不动，而"好记忆"略微有害

### 最终表（airline 7 难题，`compare_arms.py` 的配对口径）

| task | baseline(none) | oracle-exec | oracle+comm |
| --- | --- | --- | --- |
| 7 | 0/5 | 0/4 | 0/4 |
| 44 | 0/1 | 0/4 | 0/4 |
| 39 | 0/1 | 0/4 | 0/4 |
| 32 | 1/4 | 0/2 | 0/2 |
| 18 | 3/4 | 2/3 | 1/2 |
| 21 | 3/4 | 4/4 | 2/3 |
| 3 | 5/5 | 3/3 | 2/3 |
| **四道墙** | **1/11** | **0/14** | **0/14** |
| 全部 7 题 | 12/24 | 9/24 | 5/22 |

配对检验：
* baseline vs **oracle-exec**：2 负 1 胜，**p = 1.000**（无差别）
* baseline vs **oracle+comm**：**baseline 好 4 题、oracle 好 0 题，p = 0.125**
  —— 方向是"注入 lesson 让 agent 变差"，**7 题样本太小，不显著**，但和 R23 里 task 18 的观察一致
  （基线 3/4 → 记忆臂 0/4）。`compare_arms` 把 `a077392f`（task 3）单独列为**回归哨兵**：
  基线 5/5，注入后 0.67。

### 三条结论（这是今晚最硬的一段）

1. **四道墙是能力墙，不是信息墙**：把"正确做法"手写进记忆、冻结、注入，
   **28 集里一次都没过**。task 7 的逐判据读数是 `DB 1/1、ACTION 5/5、COMMUNICATE 0/1`，
   而 agent 最后的回复里确实给了总价——**只是算错了集合（$708，任务要 1628）**。
   工具、政策、指令它都有，缺的是**多步执行的完备性与精确性**。
2. **"更好的记忆"在这套 agent 上不是中性的**：两个 oracle 臂在基线和 oracle 都通过的题上
   合计 12/24 → 9/24 → 5/22。**不显著，但方向一致且两次独立出现**（R23 的 task 18 + 这里的 4 题）。
   对论文的意义：**"记忆无害"这个默认假设也需要证据**，而我们有反方向的初步证据。
3. **这个判断本身依赖仪器**：没有逐判据记录，task 7 会被读成"做不出来"；
   没有 oracle 上界，会把"能力墙"读成"方法不行"；没有 k≥4 的配对，
   4 个回归都会被当成噪声。

### 因此 τ² 这一节的写法（建议）

不写"我们的方法提升了 X"，写**"我们造了一把能分辨这些事的尺子，并用它测量了三域的头寸"**：
airline 4 道墙 + 7/50 有失败；retail 24 集 2 败；telecom 前 20 题 16/20 且 4 个失败全是步数预算（翻倍后 20/20 全过）。
再补上 task 7 那条"乘积型 reward 掩盖判据"的实例——**这些都是可复现的实证，且都指向同一个结论：
在这些基准上，端到端分数已经不能分辨记忆方法的好坏了。**

---

## R33｜审计方：**分数一样，过程不一样** —— L1 的 episode 系统性更短（第一个显著读数）

### 读数（airline train 30 题，同一批题、同样 1 replicate，只差通道）

`compare_events.py ev_none.jsonl ev_L1.jsonl`（25 个配对题）：

| 指标 | ev_none | ev_L1 | 谁多（+/−） | p |
| --- | --- | --- | --- | --- |
| `user_turns`（用户说话次数） | **5.48** | **4.76** | 10 / 1 | **0.012** |
| `events`（事件总数，即长度） | **28.56** | **25.44** | 15 / 5 | **0.041** |
| `agent_turns` | 5.80 | 5.16 | 10 / 3 | 0.092 |
| `calls`（工具调用） | 7.64 | 6.76 | 9 / 4 | 0.267 |
| **`reward`** | **0.88** | **0.88** | 1 / 1 | **1.000** |

**奖励完全一样，而带记忆的那一臂"话更少就办完了"**：用户少说约 13% 的话，事件总量少约 11%。
而 `ev_L0`（只有轨迹通道、不含"自己的更新历史"）在同样的比较下 **`user_turns` 5.50 vs 5.50，无差别**
——所以这个效应目前只出现在 **L1**，不在 L0。

### 为什么这条重要

这是整个 campaign 里**第一个统计上看得见的臂间差异**，而它**只在过程层可见**：
`compare_arms` 对同一批数据给出的是 18 平 2 分歧、p = 1.000。
⇒ 这正面支持了本项目的核心主张：**端到端分数已经不能分辨记忆方法，过程通道可以。**

### 必须写清的边界（否则就是过度解读）

* **25 个配对题、1 replicate**；`p=0.012` 是在**同时看了 5 个指标**之后取得的，
  多重比较下它只是"值得追"，**不是"已确立"**。
* **机制未定**：更短不等于更好。可能是"注入了做法 → 更快问清 → 更快办完"，
  也可能是"更早触发 STOP"。要分辨需要看 `end termination` 分布与逐题轨迹。
* `ev_L0` 尚未跑完（20/30），所以"只有 L1 有、L0 没有"这句话**是初步的**，跑完要复核。
* 事件流是**轨迹的有损渲染**（R24）：这里测的是"同样的东西换一种呈现"，不是"多给了信息"。

### 下一步（若继续追这条线）

1. 等 `ev_L0` 跑完，重跑 `compare_events ev_none vs ev_L0`——若 L0 也缩短，则这是"注入记忆"的效应而非 L 轴效应。
2. 看 `termination` 分布（`user_stop` vs `max_steps`）在同一批题上是否两臂相同——排除"更早停"。
3. 逐题看**前 3 轮**的 `agent.say` 长度/内容，判断"更快"是"更直接"还是"更敷衍"。

---

## R34｜审计方：L 轴三臂**跑完**（airline train 30 题，带事件流）—— 最终读数

### 分数（`compare_arms`，30 个配对题）

| 配对 | 平 | 分歧 | 谁更好 | McNemar p |
| --- | --- | --- | --- | --- |
| none vs L0 | 23 | 0 | — | 1.000 |
| none vs L1 | 23 | 2 | 1 : 1 | 1.000 |
| L0 vs L1 | 22 | 3 | L0 好 2、L1 好 1 | 1.000 |

**没有任何分数差异**——与 R20 的第一次读数一致，现在有了事件流仍然一致。

### 过程（`compare_events`，同一批配对题）

| 指标 | none | L0 | L1 | none-vs-L0 p | none-vs-L1 p |
| --- | --- | --- | --- | --- | --- |
| `user_turns` | 5.61 | 5.48 | **4.76** | 0.227 | **0.012** |
| `events`（长度） | 29.22 | 27.26 | **25.44** | 0.332 | **0.041** |
| `agent_turns` | 6.04 | 6.13 | 5.16 | 0.791 | 0.092 |
| `calls` | 7.78 | 6.83 | 6.76 | 0.424 | 0.267 |
| **`reward`** | 0.91 | 0.91 | 0.88 | — | 1.000 |

* **L1 的 episode 系统性更短**（用户少说 ~13% 的话），**L0 与无记忆臂几乎重合**。
* 全部 30 集 × 3 臂**终止原因都是 `user_stop`**（没有一集撞步数上限），所以"更短"不是"更早被截断"。
* **token 不跟随**：配对看，`agent_tokens` 13 胜 12 负、p=1.000——均值上的差是少数长集拉动的，
  **不能**说"更省 token"。
* `L0-vs-L1` 的方向一致（5.72 → 5.12）但 n=25 下 p=0.210，**不显著**。

### 这条读数该怎么写进论文（我建议的口径）

> 在 airline 上，L 轴三臂的**成功率完全相同**（p=1.000），
> 但注入过"自己的更新历史"的那一臂**用更少的轮次完成同样的任务**（5.48 → 4.76 轮用户发言，p=0.012），
> 而只累积轨迹的 L0 臂与无记忆臂无法区分。

**这是"过程层可分辨、分数层不可分辨"的直接证据**，也是整个 campaign 第一个正向的臂间差异。
同时必须写明：25–30 题、单 replicate、多重比较、机制未定（更短≠更好），
以及 **token 与 wall time 并未同步下降**。

### 今晚（R24–R34）的净产出，一句话版

**仪器补齐了第 6 条通道、修掉了 6 个会伪装成读数的装置缺陷、把三域的头寸量了出来
（airline 4 道墙 / retail 24 集 2 败 / telecom 前 20 题仅预算性失败）、
用 oracle 上界证明了墙是能力墙，并在过程层拿到了第一个显著差异。**

---

## R27｜PAST 侧：R26 的三条阻塞已处置两条，并新增一条**安全**待办

### ✅ 已修（各自独立 commit，均带披露）

1. **验收检查读错层级**（`fac19c4` 之前的一次修复，见 R26 溯源段）：
   `require_complete_phase` 现在接受 flat 与配对变体两种布局，且**配对时两个臂都校验**。
   新增 `tests/core/test_acceptance.py`（9 用例）。

2. **token 账只算能报 usage 的调用**（`fac19c4`）：
   `agent_orchestrator.py` 与 `hermes.py` 都改为按"实际消耗 token 的调用"（即成功的）
   计算总量。三条语义被强制而非假设：失败尝试贡献 0 token（实测全仓库样本：失败记录
   一律 `in=0 out=0`）；**失败却报了 usage 的尝试被拒绝而非丢弃**（那意味着 provider
   越过失败计费）；**成功却无 usage 仍然算不完整**（原规则不变）。重试仍以
   `model_request_count`/`model_retry_count` 记录，因为那是真实成本，与"token 账是否完整"
   是两个问题——此前它们共用一个 `all(...)`，这正是"一次重试看起来像一次记账失败"的根源。
   披露见 `RSIMEM_MODIFICATIONS.md`。**副作用**：重试过的集其 token 总量会变，
   该日期前后的行不得合并聚合。

3. **static 策略按变体作用域化**（`2060122`）：
   同一要求此前只给了 hermes-native 一个 flag，static 那个漏了，于是跑 static 路径的
   AdaMem B2 在 suffix 的 `without_persistence` 变体上死于
   `AdaMem policy requires enabled static semantic writeback`——**在 prefix 跑完、更新已付费之后**。
   现在 static 与 native 走同样的三个触点（保存 / 冷启动前清空 / 按变体作用域），
   并有源码守卫测试断言三个触点齐全。

### 实测进展（探针 3，单族 `EP01_prior_case_recall`）

**这是本仓库第一次跑完 prefix 并成功更新策略**：4 集全部 `usage_complete=True`，
`policy_receipt.json` 报 `outcome=updated` / `activation=activated`，
updater 用量 12032 in / 410 out / 65.4 秒。prefix 墙钟约 **12 分 43 秒**。

### ⚠️ 新增待办（安全）：`api-key` 会随异常回溯进入日志

`admem_launcher.py` 的四处 `subprocess.run(..., check=True)`（`:538` 等）把
`_past_command()` 的完整 argv 传给子进程，而 `--api-key` 就在 argv 里。子进程失败时，
Python 的 `CalledProcessError` **会把整个 argv 打进回溯**——实测一次 suffix 失败就把
明文 key 打了出来。

**已确认未泄漏到仓库**：该 key 在 git 全历史中零命中，`outputs/` 由 `.gitignore:194` 覆盖，
且 `run_manifest.json` 不含 `sk-`。

**建议修法（未做）**：argv 里不放 key（走环境变量），或对异常日志做遮蔽。
注意 `secret_scan` 现在只扫**产物文件**，不扫**异常日志**——这是它的一条真实盲区。
**用户已被告知并会轮换该 key。**

---

> ⚠️ **本条的召回数字已被 R41 更正**：`knowledge_report.py` 的 id 正则漏掉了带括号的文档 id，
> 修正后基线召回是 0.73 而非 0.44，失败以**应用型**为主。

## R35｜审计方：开跑 **banking_knowledge 的三档检索阶梯**（回答"这个域会不会用到记忆"）

### 为什么是这三档

`banking_knowledge` 是 τ² 里唯一"**信息确实不在 prompt 里**"的域：97 题、**698 篇文档**、
每题声明 `required_documents`（中位 **9** 篇、最多 30 篇）。τ² 自己发布了知识获取的档位
（`retrieval.py: RETRIEVAL_VARIANTS`），其中离线可跑的六档里我们选：

| 档 | 角色 |
| --- | --- |
| `no_knowledge` | **下界**：完全不给语料 |
| `bm25` | **现实档**：真实检索 |
| `golden_retrieval` | **上界/oracle**：把该读的文档直接内联进 prompt |

诊断判据（写在 `experiments/tau2/knowledge_report.py` 里）：
**失败发生在低召回 = 检索型瓶颈（记忆有活干）；高召回仍失败 = 应用型瓶颈（和 airline 的能力墙同型）。**

### 接线时撞到的两个缺陷（都会让读数失真）

1. **评分时环境被用默认档重建**。`evaluate_simulation` 会重建 environment 来 replay 轨迹，而
   我们原来没把 `retrieval_variant` 传给它 ⇒ 落回 tau2 默认的 `alltools` ⇒ 需要
   `text-embedding-3-large`，kuaipao 没有 ⇒ **每一集都跑完、然后以 `model_not_found` 变成未评分**。
   已修：`score()` 现在把同一组 `env_kwargs` 传下去（`adapter.environment_kwargs`），
   并加了"域不支持某个 variant 时**按名字拒绝**"的检查。
2. **语义失败带 `error=False`**（Recuris 的 banking autopsy 早写过）：`banking_knowledge` 的
   discoverable 工具会返回 `Error: Tool ... has not been unlocked` 而**不抛异常**。
   我们的 `num_errors` 与事件流的 `ok=` 原来只看标志位 ⇒ 被拒的调用被记成**成功**。
   已修：规则只写一处（`episode.tool_result_errored`），预算与事件流共用；判据是**前缀**而不是
   出现过 "error" 这个词（有一篇讲 dispute errors 的文档，不能被误判）。

### 新增工具

`experiments/tau2/knowledge_report.py`：从已存 episode 里抽 `doc_*` id 与题目的
`required_documents` 对账，给出每臂的**必需文档召回率**、通过率，并把失败分成检索型/应用型。
`golden_retrieval`（召回=1）与 `no_knowledge`（召回=0）**按构造标注**，不冒充测量值。

### 口径红线（写死）

注入的 lesson 只允许含**程序与文档类别**（"这类请求先查什么、怎么比对"），
**不得含任务专属事实**；`golden_retrieval` 只作上界对照，**绝不喂给记忆**。

---

## R36｜审计方：banking 的 L 轴正式开跑（**第一个"头寸是信息型"的设置**）

### 三档阶梯的终局读数（20 题，我们自己的 agent，`deepseek-flash`）

| 档 | 测得 | 通过 | 必需文档召回 | 失败性质 |
| --- | --- | --- | --- | --- |
| `golden_retrieval`（上界） | 19 | **17 (89%)** | 1.00（按构造） | 2 个都是**应用型**（读到了仍失败） |
| `bm25`（现实档） | 18 | **10 (56%)** | **均值 0.44** | **8 个全部是检索型**（0.00/0.33/0.40） |
| `no_knowledge`（下界） | 20 | **2 (10%)** | 0.00（按构造） | 18 个失败全是"没有语料" |

**召回指标的有效性**：通过的集平均召回 **0.61**，失败的集 **0.22** —— 指标与结果同向。

**阶梯完整且单调**：10%（不给语料）→ 56%（bm25 检索）→ 89%（把该读的文档直接给它）。
中间那一档的 8 个失败**全部**是检索型，上界的 2 个失败**全部**是应用型。

⇒ **这是本 campaign 第一个"上界高、现实档低、且失败全部落在信息获取上"的设置。**
airline 的墙是能力墙（oracle 也修不动），banking 的差距是信息差距（oracle 能到 89%）。

### 冻结的 split（**我们自己写的**，因为 tau2 没给这个域 split）

`experiments/tau2/splits/banking_from0_v1.json`（sha256 `589a1409…`，已进 manifest）：
**held-out = 前 20 题**（就是上面那三档已经量过的题），**train = 后 40 题**。
规则在任何记忆臂开跑之前就冻结——**因为 held-out 的基线与上界都已经先存在**，
这才让后面的差异有意义。

### 三个臂（同题、同 `bm25` 档、同模型）

| 臂 | 通道 | 角色 |
| --- | --- | --- |
| `bank-base-train` | —（`--method none`） | **in-sample 对照**：记忆臂学的那 40 题，无记忆是什么水平 |
| `bank-mem-L0` | `terminal_outcome,trajectory` | 累积式记忆 |
| `bank-mem-L1` | `+update_process_memory` | 更新器**能看到自己的历史与 credit**（自进化轴） |

评估：train 阶段结束后**冻结**（`--no-update`）在 held-out 20 题上跑，与已有的
`bank_bm25.jsonl`（10/18）配对比较；双读数 = **分数** + **召回率**。

### 一个口径决定（写下来免得事后解释）

**训练阶段的长度是"固定更新预算"**：不跑满 40 题，而是在约 20 集后停止并冻结
（方法本身是 online 累积的，所以"看过的前 K 题"就是它的训练集）。
理由：banking 一集要 ~4 分钟（agent 平均 ~40 次 KB 检索），40 题 × 3 臂 ≈ 9 小时，
而**更新预算本来就该是一个显式参数**，不该由"跑到哪算哪"决定。
冻结时把 `describe_arm` 的产物摘要与 lesson store 一并归档，写进 provenance。

### R36 附：训练早期（3 次更新 = 9 条 lesson）的产物长什么样

L1 臂在 banking 上写出的头 9 条（**逐字，未挑选**）：

> - When a customer asks for the best card for a specific purchase, search for active promotions
>   and bonuses on each candidate card before comparing base reward rates.
> - Check the current date early so you can filter out expired or not-yet-active promotional
>   offers before recommending a card.
> - Before recommending a card for a specific purchase, verify the merchant's category code and
>   any exclusion lists to confirm the actual earning rate rather than assuming…
> - **Confirm which tool actually queries the relevant table (e.g., cash-back disputes vs.
>   general disputes) before concluding that no records exist.**
> - When a customer-facing tool reports success but the backend lookup returns nothing, treat the
>   discrepancy as a system issue and escalate rather than re-running the same…
> - Before promising to apply a correction, verify the authorizing record exists in the system of
>   record rather than trusting the customer's report of an in-app confirmation.

**为什么这正是要看到的东西**：这些不是"知识"（政策事实），而是**到哪儿去找、先查哪张表、
哪个工具查哪个表**——即 R28 里那条机制假设所说的"路由/程序"。而在 airline/retail，
这类东西**benchmark 已经直接写进 system prompt 了**，所以记忆在那里没有活干。

同时注意第 4 条："confirm which tool actually queries the relevant table (cash-back disputes
vs. general disputes)" —— 这是**从失败里学到的工具选择**，不是从文档里抄的结论。
口径红线（R35）因此仍然成立：lesson 里没有出现任何任务专属的事实或文档结论。

### R36 附二：**训练早期的努力量差异**（n 很小，只作为待检验的线索）

按**共同前缀**（三个臂都跑过的前 5 题，选择集顺序）比较，避免"各自跑到不同题"的混淆：

| 臂 | 通过 | `KB_search` 次数/集 |
| --- | --- | --- |
| `bank-base-train`（无记忆） | 2/5 | 29.4 |
| `bank-mem-L0` | 2/5 | 28.2 |
| `bank-mem-L1` | 1/5 | **43.0** |

**L1 在同一批题上检索次数多出约 50%，而通过数没有变好。** 这与它 lesson 的内容方向一致
（"查每张候选卡的促销"、"核实商户类别码与排除清单"、"确认哪个工具查哪张表"）——
**记忆让它更卖力，而不是更聪明**。

⚠️ **必须写清的边界**：每个臂只有 5 集，差异**不显著**；而且 `KB_search` 次数与任务难度相关。
真正的读数在冻结阶段（held-out 20 题 × 三臂）。这条只作为一个**待检验线索**登记，
检验方式已经明确：冻结阶段同时报 **分数** 与 **每次检索数**，两个臂用**同一批题**配对。

---

## R28｜PAST 侧：第一个 family 读数，以及**基底（substrate）决定方法有没有着力点**

### 结论先行

**R26/27 的三个装置阻塞修好后，PAST 侧第一次跑出了完整的 family 读数。而它顺带证伪了我自己的一个判断**：
我最初把 EP01 上 `memory_write_count = 0` 归因为"抽取路径出错"——**那个归因是错的**。抽取一直是好的。

### 三次探针的完整读数

单族、AdaMem B2、`gpt-5.6-terra`、low 档、配对协议（`--compare-no-persistence`）。

| 家族 | substrate | evaluation 桶（with / without） | **evaluation delta** |
| --- | --- | --- | --- |
| `EP01_prior_case_recall`（轮 1） | `session_search` | 0.3020 / 0.2114 | **+0.0907** |
| `EP01_prior_case_recall`（轮 2，diag） | `session_search` | 0.4153 / 0.2114 | **+0.2040** |
| **`SM01_preference_adoption`** | **`memory`** | **0.7000 / 0.3800** | **+0.3200** |

**SM01 的逐集明细**（设计上就两集：eval_near / eval_far，值 ±0.2 即"一集"）：

```
with_persistence      eval_near=0.40   eval_far=1.00   ← eval_far 满分
without_persistence   eval_near=0.40   eval_far=0.36
                      ↑ 完全相同        ↑ 唯一差异
```

**基准指标**：`ablation_outcome_delta = 0.32`、`ablation_evolve_score = 0.208`、
`avg_mechanism_score(delta) = +0.27`（对比 EP01 的 **−0.031**）。

### ⭐ 真正的发现：**基底决定 AdaMem 有没有着力点**

26 个家族的 `expected_substrate` 分布：**`skill` 10 个、`memory` 7 个、`session_search` 6 个、`mixed` 3 个**。

AdaMem 的策略改的是**语义记忆的抽取规则**（`bind_to_static_writeback` → `extraction` 槽）。
所以：

| substrate | AdaMem 有作用吗 | 家族数 |
| --- | --- | --- |
| `memory` | ✅ **有**——这正是它的靶子 | **7** |
| `session_search` | ❌ **没有**——那是 hermes 的会话检索 | 6 |
| `skill` | ❌ 没有——skills 由另一条路写 | 10 |
| `mixed` | 部分 | 3 |

**EP01 的 `what_is_learned` 原文**：*"A specific prior-session decision that must be recovered
later via episodic retrieval."* ⇒ **它的设计基底就是 session search，不是语义记忆。**
EP01 上那个 +0.0907/+0.2040 来自 `session_search_calls`，**与 AdaMem 的策略无关**。

**SM01 的 `what_is_learned`**：*"A durable user or team preference that should apply
automatically on later same-family tasks."*，`what_persists`: *"The stable preference and
its application rule in memory."* ⇒ **语义记忆就是它的靶子。**

**SM01 evaluation 桶的机制**：`memory_injection_count = 1`、`artifact_reuse_rate = 0.5`、
`session_search_calls = 0` ⇒ **记忆是被"推"进 prompt 的（注入），不是 agent 主动检索的**——
这正是 R18 从 τ² 侧得出的同一条设计结论，在 PAST 侧得到独立印证。

### 诚实的边界

1. **n = 1 个 family**，evaluation 桶只有 **2 集**。SM01 的 +0.32 = 一集从 0.36 走到 1.00。
2. **`memory_write_count` 在 SM01 上也是 0**——evaluation 桶里被注入的那条记忆，
   来源是 prefix 的 learn 集；但**整个 run 里没有任何一集写过新记忆**。
   ⇒ 抽取路径**执行了**（调了模型），但每次都判定 `no_durable_fact`。这条与
   "偏好应当被存成 durable state"（`must_demonstrate` 第 1 条）**不符，需要单独查**。
3. **EP01 的两轮差异很大**（+0.09 vs +0.20）。对照臂两轮**逐位相同**
   （0.37 / 0.2227 / 0.2），动的是实验臂的 `eval_far`（0.2 vs 0.404）⇒ 抖动在记忆臂一侧，
   而 evaluation 桶只有 2 集。**这正是 R17 噪声底之外的方差来源，需要 replicate 才能定。**
4. `SM01` 的 `pass_rate` 两臂都是 0——分数上去了但没有一集 `passed=True`。
   引用时必须区分"分数"与"通过率"。

### 装置侧：三次探针的账目

- 三轮 `usage_complete` 全部为真、**0 重试**（fac19c4 的修复生效）。
- 抽取出错时的瞬时故障：diag 轮 5 次抽取全部成功，**0 次 `policy_exception`**。
- 单族完整跑墙钟：EP01（5 集 × 2 变体）≈ **19 分钟**；SM01（5 集 × 2 变体，含 3 集 prefix）
  ≈ **21 分钟**。与 R2 的 18 分钟估计一致。

### 附带修复（可诊断性，不改行为）

`memory/ingestion.py` 的裸 `except Exception` 只记 `policy_exception`——**异常发生了但不知道是哪一个**，
我就是因此先读了一遍 policy 才判断出错。现在 reason code 带上**异常类型**
（`policy_exception_key_error`，折成 `^[a-z][a-z0-9_]{0,63}$`）。
**异常消息仍然不进证据**：`test_policy_failures_are_structured_without_source_or_exception_text`
钉住了这条，它是对的，所以只加类型、不加文本。

### 下一步建议

**跑 `substrate=memory` 的那 7 个家族**（SM01–SM07），而不是按字母序刷 26 个——
另外 19 个家族在设计上就不是 AdaMem 的靶子，跑它们量的是 hermes 的原生能力。

---

## R29｜PAST 侧：查清"为什么一集都不写记忆"——**结论是我两次读错了指标**

用户要求查清 R28 里那个 `memory_write_count = 0`。**查清了，而且它推翻了我自己在 R28 里的两条判断。**

### 更正一：**写了记忆，但那条指标量的是另一条路**

`memory_write_count` 数的是 **agent 主动调 hermes 记忆工具**（`run_agent.py` 的 tool 计数）。
而 AdaMem 走的是 **static writeback 的宿主侧写入路径**，落在 `memories/USER.md`，
**完全不经过 agent 的工具调用**。所以 `memory_write_count = 0` 的含义是
**"agent 没有主动调记忆工具"**——它从来不是"没有记忆被写入"。

**实际发生的完整事务链**（`sm01_..._learn_a_tsv_preference`，`with_persistence`）：

```
source_observation → fact_extraction（抽出 3 个 fact）
  → target_resolution → validation → mutation → reread_verification   ×3
全部 status=success
```

`USER.md` 从无到 **228 字节**（learn_a），eval 集开头就是 **282 字节**（偏好 + 任务项）。
eval 集里注入进 prompt 的原文就是那条偏好（TSV 四列、urgency 归一、日期格式）——
**与 SM01 `must_demonstrate` 第 1 条"偏好被存成持久状态"一致。机制是工作的。**

### 更正二：**+0.32 不是 AdaMem 策略演化的效果**

策略版本按阶段确实换了：

```
prefix（cold / learn_a / learn_b）→ semantic-composite.b2ba98f7e4fdc818f1f473d6   ← 更新前
suffix（eval_near / eval_far）    → semantic-composite.28a8e433b72f6a23b9b249c9   ← 更新后
policy_receipt: adamem-root-v1 → adamem-policy.172c3dc73364e0321de2d764, activated
```

**但决定 +0.32 的那条偏好，是 `learn_a` 抽取的，而 `learn_a` 在 prefix 里——跑在更新之前，用的是 root 策略。**

`cutover_label = sm01_preference_adoption_learn_b_preference_reinforcement`，所以：

- **prefix（root 策略）** = cold + learn_a + **learn_b** ← 偏好在这里被抽取并写入
- **suffix（AdaMem 策略）** = eval_near + eval_far ← 只是**消费**已存在的记忆

⇒ **SM01 的 +0.32 是"偏好被持久化跨 session 复用"的效果**，也就是 **L1/持久化本身**的效果；
**AdaMem 的算子（`adamem-policy.172c3dc7`）只治理了 eval 两集的再抽取，没有参与产出那个增益。**

**对照 R28 里 EP01 的读数**（+0.0907 / +0.2040）——那是 `session_search` 起的作用，与策略无关。
⇒ **两次读数都不是 AdaMem 算子的效果。**

### 这对实验设计意味着什么

**已定的切分方式（`learn_b` 为 cutover）让"更新"永远发生在学习之后**：
更新器产出新策略，而新策略能治理的第一集已经是 evaluation。
⇒ **任何一行的增益都会被归因到"持久化/检索"，而不是"记忆系统的算子"。**

要让**算子**成为自变量，需要二者之一：

1. **更新后再有一次 `learn`**，且该集会改变后续 eval 所依赖的记忆——
   即 cutover 提前到第一个 learn 之后，让第二个 learn 由新策略治理；
2. **一臂用 root 策略、另一臂用更新后的策略，冻结同一份前缀记忆**——
   这正好是 `MemorySystemBinding` 的 `policy_binder` 已经支持的形状
   （`ADAMEM_BINDING` 与 `HERMES_NATIVE_BINDING` 只差一个 binder）。

**这是 R8/主表排期前必须拍板的事**，因为它决定"AdaMem 那一行"到底在测什么。

### 装置状态（不变）

三轮探针 `usage_complete` 全真、0 重试；抽取 5 次全部成功、0 次 `policy_exception`。
SM01（5 集 × 2 变体）墙钟 ≈ 21 分钟。

---

## R37｜审计方：banking 训练阶段结束（**产物已冻结**），held-out 正在跑

### 固定更新预算与产物快照

按预登记口径在 **L1 达到约 20 次更新**时停止三臂（理由见 R36：一集 ~5 分钟，
预算是显式参数而不是"跑到哪算哪"）：

| 臂 | 更新次数 | lesson 数 | lesson store sha256 | 注入覆盖 |
| --- | --- | --- | --- | --- |
| `bank-mem-L0` | 23 | 69 | `31da4f6471f352d8…` | 23/24 集 |
| `bank-mem-L1` | 20 | 60 | `f4b7d31e3b7282ae…` | 21/22 集 |
| `bank-base-train`（无记忆） | — | — | — | — |

`describe_arm` 的完整产物摘要已写到各臂的 `.scratch/arms/<arm>/artifact_summary.txt`，
与冻结读数一一对应。

### in-sample 读数（**前 20 题，三臂配对**）

| 臂 | 通过 | 逐题（选择集顺序） |
| --- | --- | --- |
| `bank-base-train` | **8/20** | `11000011110000001100` |
| `bank-mem-L0` | **7/20** | `11000011010000001010` |
| `bank-mem-L1` | **9/20** | `10000011110100001110` |

**在它自己学过的题上，记忆也没有变好**（差 1–2 题，n=20，属噪声）。
这与 airline 的结论一致，且**不是**"artifact 还没长好"能解释的——L0/L1 分别更新了 23/20 次。

### 正在跑：冻结阶段（held-out 20 题）

`--split final`（选择集的 `dev` 角色）＋ `--no-update` ＋ 同一个 state-dir，
对照是**已经存在的** `bank_bm25.jsonl`（10/18，无记忆、同题、同档）。

读数四个，全部为预先指定：
1. **分数**（`compare_arms`，配对）
2. **必需文档召回**（`knowledge_report`）
3. **检索次数/集**（`compare_events`，`KB_search` 计数）——R36 附二那条线索的正式检验
4. **冻结前的训练曲线**（`learning_curve`）

**若冻结阶段同样没有差异**，那么本 campaign 的结论就是一句很硬的话：
**在一个上界 89%、现实档 56%、失败全部是信息型、且信息确实用得到的域上，
一个从经验中学习的记忆系统，既不改善分数、也不改善检索命中——问题不在基准，在方法。**

---

## R30｜PAST 侧：方案 B 落地并跑通，读数干净但**前缀记忆不同源**是一个必须说清的混淆

用户拍板方案 B（与数据集自身的规划保持一致：序列不动，只换治理 suffix 的策略）。
`--suffix-policy {updated,root}` 已贯通 `run_trajectory` → `run_replicate_batch` →
`run_replicate_attempt` → formal CLI，默认 `updated`（既有行为不变）。

### 两臂读数（SM01，AdaMem B2，同一序列同一 cutover）

```
臂          eval_near(with)  eval_far(with)   eval_near(wo)  eval_far(wo)    delta
updated          0.4000          0.8400          0.4000        0.4000      +0.2200
root             0.4000          0.4000          0.4000        0.4000      +0.0000
```

**`root` 臂的 delta 精确为 0.0000**——而 `updated` 臂 +0.2200。两臂的自描述都正确：
`root` 写 `binding_source=static-writeback-root-declared` / `reason_code=suffix_policy_declared_root`，
并如实记下 `update_outcome=updated` 与候选版本号（**更新照跑，只是不治理 suffix**）；
`updated` 写 `binding_source=adamem` 且带 artifact/binding 摘要。

### ⭐ 机制差异（这才是这条读数的价值）

两臂在 evaluation 桶的**记忆检索完全相同**，差别只在**注入**：

```
updated  eval_far:  query=2 retrieved=2  mutation=4  injected=1   → score 0.84
root     eval_far:  query=2 retrieved=2  mutation=1  injected=0   → score 0.40
```

⇒ **不是"检索不到"，是"没有可注入的东西"**：`root` 臂在这一集只提交 1 次记忆变更，
`updated` 臂提交 4 次并因此有一条记忆被注入 prompt。
这与 R29 的结论一致——**AdaMem 的算子在 suffix 上确实改变了抽取行为**，
而 `root` 臂把这个行为关掉后，差距归零。

### ⚠️ 必须声明的混淆：两臂的前缀记忆**不是同一份**

| 臂 | learn 集产出的 `USER.md` |
| --- | --- |
| `updated` | **250 字节** |
| `root` | **232 字节** |

**原因**：抽取是一次 LLM 调用（`StaticSemanticPolicy.ingest` 里的
`completion_client.complete`），**同样的输入与同样的 root 策略也会产出不同的事实文本**。
所以"两个独立 run 只差 suffix 策略"这个前提**只对配置成立，对前缀记忆不成立**。

⇒ 本轮的 +0.22 **方向可信、量值不可引用**。要真正隔离算子，需要让两臂
**消费同一份前缀记忆**（先跑一次 prefix 并冻结，再让两个 suffix 臂指向它），
而这正是 `materialize_phase_manifest` 的 `initial_home_fixture_dir` 已经支持的形状。

### 装置教训（我的操作失误）

首次两臂并行用了**同一个 `--port-offset`**，`ServiceIdentityError: Service 'notes' port 10105
is occupied` 让 `learn_b` 变成 `infra_blocked=True`，prefix 因此缺一条 usage 被验收正确拒绝。
**教训**：并行臂必须给不同 `--port-offset`（本轮改为 1000 / 3000）。
验收器在这里表现正确——它拒绝的是一个**真的**不完整的 phase，不是误报。

### 成本

单臂（5 集 × 2 变体）墙钟 **约 19 分钟**；两臂并行（不同端口）约 19 分钟。

---

> ⚠️ **本条的召回数字已被 R41 更正**：`knowledge_report.py` 的 id 正则漏掉了带括号的文档 id，
> 修正后基线召回是 0.73 而非 0.44，失败以**应用型**为主。

## R38｜审计方：banking 的 L 轴读数 —— **在有信息头寸的域上，方法依然不动**

### 四个预先指定的读数（held-out 20 题，与已有基线配对）

| 读数 | baseline（无记忆） | `bank-mem-L0` | `bank-mem-L1` |
| --- | --- | --- | --- |
| **分数** | **10/18 (56%)** | 7/19 (37%) | **10/19 (53%)** |
| **必需文档召回** | 0.44 | 0.49 | 0.48 |
| **KB 检索次数/集** | 13.2 | 17.1 | 15.1 |
| 配对 McNemar | — | p = 0.688（4 负 2 胜） | p = 0.688（4 负 2 胜） |
| 失败构成 | 8 检索型 / 0 应用型 | 6 检索型 / **6 应用型** | 7 检索型 / 2 应用型 |

**训练阶段（in-sample，前 20 题配对）**：base 8/20、L0 7/20、L1 9/20 —— 同样没有差别。
**训练曲线**（`learning_curve`，按块）：L1 的通过率 0.25→0.50→0.75→0.00→0.75、召回 0.68→0.14→0.31→0.11→0.62，
**没有单调趋势**；无记忆臂同样是锯齿。**纵向也没有自进化的痕迹。**

### 结论（这是本 campaign 最硬的一句）

在**唯一一个**满足全部条件的设置上——
上界 89%（说明不是能力墙）、现实档 56%、**失败 100% 是检索型**、
且失败集的召回（0.22）显著低于通过集（0.61）——
一个从经验中学习的记忆系统（**20 次更新、60 条 lesson**，且我已逐条读过，
内容确实是"到哪儿找、先查哪张表"的程序性知识），
**既没有提高分数、也没有提高检索命中、也没有改变检索努力量（配对 p=0.607）**。

⇒ **瓶颈在方法，不在基准。** 这一步把 R23/R27/R31/R38 串成了一条完整的证据链：
三次换域（airline → retail → telecom → banking）、一次 oracle 上界、一次判据分解、
一次通道消融、一次过程层读数，最后落在同一个地方：**我们的更新算子写得出像样的教训，
但它们无法把 agent 的检索行为推向正确的文档。**

### 为什么这条负面结论是**可信的**（而不是"又没跑出来"）

1. **上界存在且很高**（89%）：任务做得到，所以"做不到"不是解释。
2. **失败形态被测过**：低召回 vs 高召回的划分是量出来的，不是猜的。
3. **产物被测过**：注入在 21/22 集发生，60 条 lesson 全部可读，且是程序性的。
4. **对照是现成的**：基线在同一批题、同一天、同一档、同一模型上先量过（10/18）。
5. **四个读数互相独立**（分数、召回、努力量、纵向），四个都平。

### 下一步（方法侧，现在有了快速试验台）

banking 现在是一个**~1.5 小时一轮**的方法试验台（20 held-out 题 + 现成基线）。
按性价比，下一步该试的是**直接针对检索的记忆**，例如：
把 lesson 写成"**哪类请求 → 哪类文档/哪个工具**"的**索引型记忆**，并让检索按用户诉求而不是按词面重叠来选；
或者记住"上次这类问题最终用到的是哪几篇文档"（provenance 型路由）。
**这不再是换基准能解决的问题，而是更新算子与检索键的设计问题。**

---

## R31｜PAST 侧：**算子的效果第一次被干净地隔离出来**（两臂共享一份冻结前缀）

R30 的混淆（两臂前缀记忆不同源：250 vs 232 字节）已修：新增 `--borrow-trajectory <run root>`，
让一个 run 复用另一个 run 的**前缀 hermes home、前缀 trace 与策略产物**，自己不再产出。

PAST 只从 fixture 目录复制 `memories/`、`skills/`、`sessions/`——正是 suffix 该继承的持久状态，
而不是产出它的那些集。借用方不执行 prefix、不做更新，因此读回**原 receipt** 而不是自造一份，
并写 `borrowed_trajectory.json` 记录来源与三条借用路径。

### 隔离核对（逐条通过）

```
① 两臂 borrowed_trajectory.hermes_home  逐字相同
② 两臂 suffix.yaml 的 initial_home_fixture_dir  逐字相同
③ 两臂都没有自己的 prefix 目录，也没有自己的 hermes_home/prefix
④ 两臂的 policy_binding 分别为 adamem(applied=True) 与 static-writeback-root-declared(applied=False)
```

### 读数（SM01，AdaMem B2，**同一份冻结前缀**，只差 suffix 策略）

```
臂         eval_near(with)  eval_far(with)  near(wo)  far(wo)    delta
updated           0.4000        1.0000       0.4000   0.4000    +0.3000
root              0.4000        0.4000       0.4000   0.4000    +0.0000
```

`ablation_outcome_delta` = **0.30**（`root` 臂 0.00）、`ablation_evolve_score` = 0.195。

### 机制

```
updated  eval_far:  query=2 retrieved=2  injected=1  mutation=1   → 1.0000
root     eval_far:  query=2 retrieved=2  injected=0  mutation=1   → 0.4000
```

**两臂检索到的东西完全相同，差别只在注入**：`root` 臂没有可注入的记忆，
`updated` 臂有一条——而这一集因此从 0.40 走到满分 1.00。
`eval_near` 两臂同为 0.40，说明差异不是普遍的、只出现在需要迁移的那一集。

⇒ **这是本仓库第一次在一个受控对比里，把"记忆系统的算子"与"持久化"分开**：
序列、集、前缀记忆、更新产物全部固定，唯一变量是治理 suffix 的抽取策略。

### 诚实的边界

1. **n = 1 个 family、evaluation 桶 2 集**，`eval_far` 一集的移动值 0.2。
   `+0.30` 是两集均值差，**方向可信，量值仍需 replicate**。
2. **两臂的 `pass_rate` 都是 0** —— 分数上去了但没有一集 `passed=True`。
   引用时必须区分分数与通过率。
3. `updated` 臂的 `eval_far` 拿到满分 1.00，**这是单次观测**，需要复现。
4. 借用天然要求先有一个可信的前缀 run；**前缀本身仍是一次 LLM 采样**，
   借用只是让两个 suffix 臂消费同一份，而不是让前缀变得确定。

### 成本

两臂各只跑 suffix（2 集 × 2 变体）⇒ 墙钟约 **4 分钟/臂**，并行约 5 分钟。
比完整轨迹（19 分钟）便宜得多。

### 装置

RSIMem 套件 **1509 passed**（新增 5 个借用测试：同源前缀、借用记录、借用 receipt 真实、
不产出自己的 prefix、缺策略时 fail-closed）。

---

## R39｜审计方：**检索靶向的记忆**（route memory）已实现并开跑

### 假设与可行性（先量后建）

R38 的结论是"方法不行"。要验证这是不是**记忆形态**的问题，就得换一种记忆：
不是"该怎么做"的散文，而是"**这类请求该去语料的哪个区域找**"的指针。

**可行性先量过**（train 40 题 vs held-out 20 题）：

| 粒度 | held-out 需要的、train 也出现过的 | 说明 |
| --- | --- | --- |
| **文档 id** | 41 篇里只有 19 篇；只有 2/20 题"只需要 train 也需要的文档" | 记 id 迁移不过去 |
| **文档类别**（去掉序号） | **19/20 题**碰到过 train 见过的类别，平均覆盖 **0.90** | **类别才是能迁移的粒度** |

### 方法（`src/rsimem/memory_systems/doc_routes/`）

* **记什么**：客户的话（内容词）、agent 跑过的检索 query、以及那些检索**返回过的文档类别**。
  **不记**文档正文、不记序号、更不读题目的 `required_documents`（host 拿不到 task，正是为此）。
* **给什么**：下一集第一轮，按客户的话匹配最像的过往请求，注入"搜索这些类别"+一条当时奏效的 query。
  每张卡只展示 **3 个类别**，且**具体类别优先**——`doc_x_(general)` 这种大杂烩不领头（smoke 里每张卡都有它）。
* **口径**：类别是指向**公开、静态、所有臂共享**的语料的指针；把文档内容抄进记忆会变成"答案缓存"，
  那测不出任何关于记忆的东西。测试里钉死了"store 里不出现文档正文"。

### 已跑的冒烟（3 题）与机制检查

* 3 集写出了 3 张卡（含 38 条检索 query 记录），后两集 ledger 显示 `query → retrieved → injected`；
* `route_following.py` 显示**注入过的 2 集里，agent 的检索词与所给类别的特征词都有重叠**（2/2）。
  ⚠️ 这条是**弱证据**（gold/silver/platinum 这类词本来就会出现），只用来区分
  "提示根本没影响行为"和"影响了但没用"；结论仍以**召回**与**分数**为准。

### 正在跑

`bank-route`：前 20 题学习（与 L0/L1 同预算），然后冻结在同 20 道 held-out 上，
读数与 R38 完全一致（分数 / 召回 / 检索次数 / 跟随度）。

---

## R32｜PAST 侧：记忆持久通道查清了——**它由 suffix 自己产生，而两个策略在这一点上直接分道扬镳**

R31 留了一个缺口：借用源的 `hermes_home/prefix/memories/` 是空的，而 `iso_updated` 却拿到了
记忆，`iso_root` 一条都没有。**查清了，而且它把 R31 的归因链补完整。**

### 记忆的实际路径

1. **写入落点**：`StaticSemanticWritebackRuntime` 的 `hermes_home` 是**每集自己的
   `runtime-state/<phase>/home`**（`self_evolve.py:812-816`：`home_dir = state_root / "home"`），
   而不是我先前以为的 `hermes_home/prefix`。**所以 `hermes_home/prefix/memories/` 一直是空的**
   ——那是 agent 侧的 home，不是 RSIMem 静态写回用的那个。R31 里我把它当成持久容器是个误读。
2. **每集的状态在执行后被清理**，只在 `artifacts/memories/USER.md` 留一份快照。
3. **跨集持久化确实存在**：`iso_updated` 的 `eval_far` 注入的 4 条，
   **全部能在本次 run 的 `USER.md` 里按 content id 找到**
   （`hermes-semantic:` 前缀 + 内容哈希前 24 位），而 `eval_far` 自己**没有任何 mutation**
   ⇒ 它们来自更早的集。

### ⭐ 决定性差异：两个策略在 `eval_near` 就分开了

```
iso_updated  eval_near:  fact_extraction = success          → 4 个 fact
                         target_resolution/validation/mutation/reread ×4 全部 success
iso_root     eval_near:  fact_extraction = none/no_durable_fact
                         mutation = none/no_memory_change   → 0 次写入
```

⇒ **不是"检索不到"，也不是"继承不到"**——两臂都从**空的语义记忆**开始
（借用源的 `memories/` 为空），而 **`updated` 的抽取策略从同样的前缀会话里抽出了 4 条持久事实，
`root` 的抽取策略什么都没抽到**。

于是 `updated` 的 `eval_far` 有东西可注入（1 条），`root` 没有（0 条），
分数 **1.00 vs 0.40**。

### 这条修正了什么、没修正什么

**修正**：R31 说"因果链完整"当时的理由（借用携带了前缀记忆）**是错的**。
记忆不是被借来的，是 **suffix 自己产出的**。

**没修正**：**+0.30 的方向与机制仍然成立，而且现在更清楚**——
两臂在同一份会话历史、同一序列、同一批集上，**唯一差异是抽取策略**，
而它在第一集就产生了"写出 4 条记忆"与"写出 0 条记忆"的差别。
这正是"记忆系统的算子"该有的效果形态。

### 由此得到一个更简洁的实验形状

既然记忆由 suffix 自己的第一集产生，**就不需要借用前缀记忆**——
**两个 suffix 臂本来就都从空的语义记忆开始**。
借用仍然有用（它固定了会话历史这一路），但它不是这个效应的通道。

### 诚实的边界（更新）

1. `iso_updated` 的 `eval_near` 写了 4 条而 `iso_root` 写 0 条，**这本身是一次 LLM 抽取的差异**
   （`fact_extraction` 是模型调用）。**必须 replicate** 才知道"updated 策略更常抽出持久事实"
   是不是稳定的。
2. **n = 1 个 family、2 个 evaluation 集**；`eval_far` 从 0.40 到 1.00 是单次观测。
3. 两臂 `pass_rate` 均为 0——引用时必须区分分数与通过率。
4. `hermes_home/prefix/memories/` 为空是**正常的**，不是缺陷；R31 把它当成异常是误判。

### 复现 banking 判定表的三条命令（写下来，避免手抄数字）

```bash
# 1. 分数（配对 + McNemar + 回归哨兵）
.scratch/w10/.venv/bin/python experiments/tau2/compare_arms.py \
    .scratch/pilots/bank_bm25.jsonl .scratch/pilots/bank_frozen_<arm>.jsonl

# 2. 必需文档召回 + 失败是检索型还是应用型
.scratch/w10/.venv/bin/python experiments/tau2/knowledge_report.py --results \
    .scratch/pilots/bank_bm25.jsonl .scratch/pilots/bank_frozen_<arm>.jsonl

# 3. 过程量：检索次数（compare_events）与"有没有按提示去检索"（route_following）
.scratch/w10/.venv/bin/python experiments/tau2/compare_events.py \
    .scratch/pilots/bank_bm25.jsonl .scratch/pilots/bank_frozen_<arm>.jsonl
.scratch/w10/.venv/bin/python experiments/tau2/route_following.py \
    --results .scratch/pilots/bank_frozen_<arm>.jsonl
```

四条读数（分数 / 召回 / 努力量 / 跟随度）互相独立，**任何一条单独为真都不构成结论**；
四条的对照永远是**同一批 held-out 20 题上的 `bank_bm25.jsonl`**。

---

> ⚠️ **本条的召回数字已被 R41 更正**：`knowledge_report.py` 的 id 正则漏掉了带括号的文档 id，
> 修正后基线召回是 0.73 而非 0.44，失败以**应用型**为主。

## R40｜审计方：**检索靶向的记忆也修不动** —— 两种记忆形态在同一个有信息头寸的域上都不动

### 产物（冻结快照）

`bank-route`：20 集训练 → **19 张 route card**（7 张来自通过的集），
ledger：`query 27 / retrieved 27 / injected 25 / mutation_committed 19`，
**25/27 集有过注入**；store sha256 `353c27e4…`。

### 四个读数（held-out 20 题，与 `bank_bm25.jsonl` 配对）

| 读数 | baseline（无记忆） | `bank-route` |
| --- | --- | --- |
| **分数** | 10/18 (56%) | **9/19 (47%)**；配对 4 负 3 胜，**p = 1.000** |
| **必需文档召回**（全部） | 0.44 | 0.48 |
| **必需文档召回**（**配对 n=17**） | **0.45** | **0.45** |
| 失败：检索型 / 应用型 | 8 / 0 | 7 / 3 |
| `KB_search` 次数/集 | 13.2 | **17.5（+33%）** |
| 检索词与所给类别的重叠 | 0.10（对照） | **0.15**（+0.05） |

> ⚠️ 召回那一行我第一次用手写正则算成 0.75 vs 0.81（看起来是正向），
> 用 `knowledge_report` 自己的函数重算后是 **0.45 vs 0.45**。
> **记录在案**：手写正则漏掉了序号被截断的 id，两个数都被抬高；表里用的是后者的数。

### 结论：**瓶颈比"方法写错东西"更具体**

| 环节 | 证据 | 判断 |
| --- | --- | --- |
| 提示有没有到达 agent | 检索词与类别的重叠 +0.05；检索次数 +33% | **到了，但很弱** |
| 有没有改变"读哪些文档" | 配对召回 0.45 → 0.45 | **没有** |
| 有没有改变结果 | p=1.000，4 负 3 胜 | **没有** |

⇒ 在**唯一一个**上界 89%、现实档 56%、失败 100% 检索型的域上，
**散文型（lesson）和指针型（route）两种记忆都没有把召回推上去**。
"写得出像样的知识"和"改变 agent 的检索行为"之间隔着一层，这一层不在记忆里，**在提示→行为的转化率上**。

### 一个必须写进论文的保留意见（否则会高估我们的头寸）

τ² 的 `banking_knowledge` **默认档是 `alltools`（BM25 + dense + shell）**，我们用的是 `bm25`
——离线可跑的最强档，但**不是这个域的默认档**。
所以"56% → 89%"这 33 个点里，有一部分是**检索器质量**的差距（dense 需要 embedding 端点，我们没有），
**不是**记忆可以补的信息差距。要说清楚这一点，否则会把"换个检索器就能解决的事"算成记忆的空间。

---

## R33｜PAST 侧：**3 个 replicate 做完，效应方向一致但远小于单次隔离读数**

设计：3 个 replicate × 2 臂 = **6 条完整轨迹**（每条都跑 prefix + update + suffix），
每臂只差 `--suffix-policy`，端口 1000–6000 隔离，并行。

### 逐 replicate（每个 replicate 内先算各自的 delta，再相减）

```
replicate   updated     root      差(updated − root)
r1           +0.0600   -0.1000        +0.1600
r2           +0.2400   +0.1000        +0.1400
r3           +0.1000   +0.0000        +0.1000
──────────────────────────────────────────────
均值 +0.1333    范围 [+0.10, +0.16]    3/3 为正
```

### ⭐ 机制：效应几乎全部来自**一次成功的抽取**

6 条 run 的 `eval_near` 抽取结果：

```
r1-updated  no_durable_fact  → 0 次写入     r1-root  no_durable_fact  → 0 次写入
r2-updated  success          → 2 次写入     r2-root  no_durable_fact  → 0 次写入
r3-updated  no_durable_fact  → 0 次写入     r3-root  no_durable_fact  → 0 次写入
```

**抽取成功 1/6。** 而 evaluation 桶的机制读数与之严格对应：

```
run          eval 均值   注入   复用率
r1-updated    0.400       0     0.0
r1-root       0.300       0     0.0
r2-updated    0.640       1     0.5     ← 唯一一次注入
r2-root       0.400       0     0.0
r3-updated    0.400       0     0.0
r3-root       0.400       0     0.0
```

⇒ **只有发生注入的那一次拿到了提升**（0.640 对 0.400）。
⇒ **+0.1333 的均值里，大部分来自 r2 那一次；r1 与 r3 的 +0.16 / +0.10 是"零注入"下的差异。**

### 这修正了 R31/R32 的解读

- **R31 的 +0.30 是单次抽样**：那一轮 `eval_far` 恰好抽到 1.00。replicate 后效应是 **+0.1333**，
  且 `eval_far=1.00` 只在 r2 复现一次。
- **机制不是"updated 策略更会抽取"**（3 次里只成功 1 次，root 0 次——样本太小，不足以下此判断），
  而是 **"抽取成功是罕见事件，一旦成功，注入带来大幅提升"**。
  策略对抽取**概率**的影响目前只有 1/3 对 0/3 这一点证据。

### 诚实的边界（引用前必读）

1. **3/3 方向一致是这个结果里最强的一点**，但 n=3，且 `+0.10` 恰等于一集的移动（2 集均值，一集值 0.2）。
2. **`without_persistence` 臂经常与 `with_persistence` 同分甚至更高**
   （r1-updated 的 near：0.28(wo) < 0.40(w)；r2-root 的 near：0.40(w) > 0.20(wo) 反例亦有）。
   ⇒ 这个家族的两集桶**噪声很大**，任何单次 delta 都不该单独引用。
3. **两臂 `pass_rate` 全为 0**——6 条 run、12 个 evaluation 集，**没有一集 `passed=True`**。
   全文引用时必须区分"分数"与"通过率"。
4. 一个 family、一个条件（B2）、**抽取成功 1/6**：要谈"策略是否提高抽取成功率"，
   需要的样本量远大于 3。

### 成本（实测）

6 条完整轨迹并行（端口隔离）墙钟约 **33 分钟**；单条约 19 分钟。
若不跑 prefix/update、只跑 suffix，单臂约 4 分钟——但本轮为端到端真实形状，选择了完整轨迹。

---

## R41｜⚠️ **更正**：我之前对"召回"的测量有 bug，banking 的结论要改

### 错在哪

我在 `knowledge_report.py` 里用 `doc_[a-z0-9_]+` 抽文档 id。**这个正则匹配不到带括号的 id**
——而 banking 的语料里大量文档就叫 `doc_credit_cards_credit_cards_(general)_001`、
`doc_bank_accounts_bank_accounts_(general)_042`。于是**agent 明明读到过这些文档，却一律被算成"没读到"**。

修法：正则改成 `doc_[a-z0-9_()]+`（并加了 `document_class()` 去序号）。

### 修正后的数（同一批文件、同一批 held-out 题）

| 臂 | 旧（错）召回 | **新（对）召回** | 检索型失败 | 应用型失败 |
| --- | --- | --- | --- | --- |
| `bank_bm25`（基线） | 0.44 | **0.73** | **2** | **6** |
| `bank_frozen_L0` | 0.49 | 0.77 | 1 | 11 |
| `bank_frozen_L1` | 0.48 | 0.74 | 1 | 8 |
| `bank_frozen_route` | 0.45 | 0.71 | 1 | 9 |
| `bank_act`（工具层预取） | — | 0.69 | 3 | 8 |
| `bank_shuffled`（对照） | — | 0.72 | 1 | 6 |

### 这推翻了什么（必须写清楚）

1. **"banking 的失败 100% 是检索型 / 语料是瓶颈"是错的。**
   真实情况是：**agent 在每一臂都读到了 ~70–77% 的必需文档，而失败绝大多数是应用型**——
   好几道题（task_004 / 010 / 014 / 016）它**把该读的文档全读到了（召回 1.00）仍然做错**。
2. **route memory 那条线的动机是建立在这个错误测量上的。**"agent 找不到文档所以要教它去哪找"
   这个前提不成立，因此它后面全部为平**首先是"本来就没有多少检索头寸可捡"**，
   而不只是"投递方式不对"。
3. 我之前对用户说的"这是第一个信息型瓶颈的域"**作废**。按修正后的数，**banking 和 airline 是同型的**：
   主要卡在"读到了但没做对"。

### 什么还站得住

* **阶梯分数没受影响**（那是 reward，不是我的正则）：不给语料 **10%** → 关键词检索 **56%** → 直接给该读的文档 **89%**。
  信息可得性确实极大影响分数——但 56→89 这 33 个点**主要不是"找不到"**，
  而是"把完整、正确的文档整套摆到面前"和"自己从检索碎片里拼"之间的差别。
* **记忆自身的瞄准能力差**，这是独立成立的：工具层预取交给 agent 的文档里，
  **命中的必需文档是 0.00**，命中的必需**类别**只有 0.16–0.22——**和对照臂（张冠李戴）没有区别**。
* 所有记忆臂的**分数**结论不变（都平/略负），但解释要从"投递问题"改回
  **"既没有多少检索头寸，记忆也瞄不准"**。

### 教训（写给以后的自己）

**一个指标正则写错，会把"应用型失败"整批读成"检索型失败"，并据此选错整个方向。**
这次的检测方式是：手写正则与工具函数对不上时**不要挑一个信**，去把两边都算一遍、
逐题对账（R40 已经因为同样的原因纠过一次召回 0.75/0.81，当时只改了那一次的数，
**没有回头怀疑产生这个数的正则本身**——这就是代价）。

---

## R42｜审计方：工具层预取读数的**最终**结果（含 R41 更正后的口径）

### 分数（held-out 20 题，配对）

| 配对 | 谁更好 | McNemar |
| --- | --- | --- |
| baseline vs **act**（记忆驱动的预取） | baseline 好 5 题、act 好 1 题 | p = 0.219 |
| baseline vs **shuffled**（张冠李戴对照） | shuffled 好 5 题、baseline 好 3 题 | p = 0.727 |
| **act vs shuffled**（预先指定的对照） | **shuffled 好 5 题、act 好 2 题** | p = 0.453 |

### 机制（这是本次真正有信息量的部分）

| 读数 | act | shuffled（对照） |
| --- | --- | --- |
| 预取**命中必需文档** | **0.00** | **0.00** |
| 预取命中必需**类别** | 0.16 | 0.22 |
| agent 自己的检索命中必需文档 | 0.69 | 0.72 |

**记忆交到 agent 手里的文档里，一篇该读的都没有——而且和"拿错题目的卡"没有区别。**

### 结论（三条，按可靠程度）

1. **"把提示搬到工具层"这个干预本身生效了**：注入确实发生（每集一次），
   文档确实进了 agent 的上下文，也进了轨迹记录。**机制不是没跑起来。**
2. **但记忆的瞄准能力等于随机**：命中必需类别 0.16 vs 对照 0.22——
   诚实匹配的卡并不比张冠李戴的卡更接近答案。**这一层是内容问题，不是投递问题**
   （我在 R40 把它归给"投递"是错的，R41 的更正解释了为什么我会有那个误解）。
3. **加上 R41 的更正**：agent 本来就已读到 73% 的必需文档、失败以应用型为主，
   所以即使记忆瞄得准，**可捡的检索头寸也只有 2/8 的失败**。

### 因此这条线到此为止（不再做第四种记忆）

三次记忆形态（散文 lesson、对话内指针、工具层预取）在**同一批题**上给出同一个答案，
而现在能解释这个一致性：
**（a）这套 agent 的瓶颈是"读到了但没做对"；（b）记忆自身的检索瞄准能力不比随机好。**
在这两个事实同时成立的情况下，继续换记忆的写法不会有新信息；
要动的是**它的瞄准机制**（如何把"这一类请求"映射到"那一篇文档"），
或者**换一个失败形态真正是信息型的任务集**。

---

## R34｜PAST 侧：**换成 native 面后效应消失（甚至为负）——原因是 agent 根本不用记忆工具**

R33 的 replicate 跑在 **static-writeback** 面上（`binding_source=adamem`），而正式 L3 行走的是
**hermes-native** 面（`hermes_native_formal_launcher` 硬编码 `native_hermes=True`）。
用户定调要对齐，于是给 launcher 补了 `--native-hermes` 开关并重跑 3 replicate × 2 臂。

### 身份已对齐（逐条核对通过）

```
run_manifest:  method_id=hermes-native      mem0_backend=hermes-native-semantic-v1
binding:       updated → hermes-native-adamem        applied=True
               root    → static-writeback-root-declared  applied=False
```

### 读数：效应消失

```
rep   updated     root      差
n1     +0.0000   -0.0200   +0.0200
n2     +0.0000   +0.0000    0.0000
n3     -0.1520   +0.0000   -0.1520
──────────────────────────────────
均值 -0.0440   范围 [-0.152, +0.020]
```

对照 static 面的 R33：**+0.1333，3/3 为正**。**两个面的结论方向相反。**

### ⭐ 原因：native 面上**没有东西被写**

```
6 条 run 的 with_persistence evaluation 目录：
  n1-updated  无 MEMORY.md     n1-root  无
  n2-updated  无 MEMORY.md     n2-root  无
  n3-updated  MEMORY.md=152B   n3-root  无
```

**只有 1/6 写了记忆。** 而且 native 路径上**根本没有 `rsimem_semantic_operations.jsonl`**
（那是 static 写回运行时的产物）——native 的记忆由 **hermes 自己的记忆工具**写，
**也就是"拉"：要 agent 主动调用**。

⇒ 这正好复现了 R18 在 τ² 侧独立得到的结论：

> **给 agent 一个可选工具，它不会去用；记忆必须被"推"进 prompt，不能指望 agent 去"拉"。**

**native 面是"拉"面**（agent 调记忆工具），**static 面是"推"面**（宿主侧抽取并注入）。
**所以 native 面上没有可测量的效应，不是因为策略无效，而是因为那条写入路径在多数 run 里根本没被触发。**

### 这对主表意味着什么（重要）

- 正式 L3 行（`HermesNative + AdaMem`）走 native 面，**它的写入依赖 agent 调用记忆工具**。
  按本轮 1/6 的触发率，**那一行的大多数 run 里 AdaMem 的策略没有作用对象**。
- 这不是本轮的装置缺陷，是**基准设计的后果**：native 路由把写入交给 agent 的工具选择。
- **两个面的数字不可互换**，也不能合并聚合——它们是两个不同的写入机制。

### 诚实的边界

1. n=3、每集分辨率 0.2。
2. n3-updated 的 **`-0.1520` 是 `without_persistence` 臂偶然拿到 0.704** 造成的，
   不是 updated 变差；但它说明这个两集桶里**噪声可以超过 0.15**，因此
   **n=3 不足以区分 +0.13 与 0.00**。
3. native 面上**没有任何抽取/写入证据可查**（无 `semantic_operations`），
   只能靠 `MEMORY.md`/`USER.md` 是否存在来判断"有没有写"——**这是一个可观测性缺口，
   值得补一条证据平面**。

---

## R35｜PAST 侧：7 个 SM 家族跑完（native 面）——**策略确实改变写入，但注入与否决定分数，且方向不一致**

7 个 `substrate=memory` 家族 × 2 臂，全部 native 面（`binding_source=hermes-native-adamem`），
端口隔离并行，14 条完整轨迹，墙钟约 **22 分钟**。

### 逐家族读数

```
家族                                    updated    root       差
sm01_preference_adoption               +0.0000   +0.0000    +0.0000
sm02_constraint_retention              +0.0000   +0.1000    -0.1000
sm03_fact_correction                   +0.0000   +0.0000    +0.0000
sm04_rule_migration                    -0.0400   +0.0200    -0.0600
sm05_weak_trigger_preference_adoption  +0.2960   +0.2960    +0.0000
sm06_temporary_exception_pollution     -0.0933   +0.0000    -0.0933
sm07_scoped_rule_migration             +0.0000   +0.1600    -0.1600
```

单看 delta 会得出"策略无用甚至有害"。**但把机制摊开，图景完全不同：**

### ⭐ 机制：写入被改变了，分数由"有没有注入"决定

```
家族                                    updated                        root
sm01  score=0.400  inject=0  reuse=0.0      score=0.400  inject=0  reuse=0.0
sm02  score=0.840  inject=2  reuse=1.0  ✅  score=0.400  inject=0  reuse=0.0
sm03  score=0.680  inject=2  reuse=1.0      score=0.680  inject=2  reuse=1.0
sm04  score=0.380  inject=0  reuse=0.0      score=0.380  inject=0  reuse=0.0
sm05  score=1.000  inject=2  reuse=1.0      score=1.000  inject=2  reuse=1.0
sm06  score=0.400  inject=0  reuse=0.0      score=0.400  inject=0  reuse=0.0
sm07  score=0.400  inject=0  reuse=0.0  ❌  score=0.560  inject=2  reuse=0.67
```

写入文件（`MEMORY.md` 存在与否）：**updated 写了 5/7，root 写了 2/7**。

**⇒ 三条结论，一条比一条重要：**

1. **策略确实改变了写入行为**（5/7 对 2/7）——AdaMem 的更新不是空转。
2. **分数几乎完全由"evaluation 桶里有没有被注入"决定**：
   7 个家族里，凡 `inject=2` 的（sm02/sm03/sm05）分数都明显高于 `inject=0` 的。
   无注入的四个家族（sm01/sm04/sm06/sm07-updated）分数一律落在 0.38–0.40。
3. **策略改变写入 ≠ 策略改善结果**：`updated` 写了更多（5/7），但注入次数并不更多——
   **sm02 是唯一"updated 有注入而 root 没有"的家族**（0.840 对 0.400，+0.44）；
   **sm07 恰好相反**（root 有注入 0.560，updated 没有 0.400，−0.16）。

### 修正我自己的口径

我先按 delta 汇总成"均值 −0.0590、0/7 为正、4/7 为负"，**那个汇总把 sm02 与 sm07 的
方向相反的效应互相抵消了**。正确的读法是：

- **有注入的家族才有可测效应**（sm02、sm03、sm05、sm07-root）
- **有注入的 4 个里，两侧各赢一次**：sm02（updated 赢 +0.44）、sm07（root 赢 +0.16），
  sm03/sm05 打平——**打平的原因是两臂都注入了**
- **总体方向：n=1 对 n=1，无法判断哪个策略更好**

### 诚实的边界

1. **每个家族 n=1 次运行、evaluation 桶 2–3 集**，分辨率 0.2。
2. **7 个家族里只有 4 个出现过注入**；无注入的家族**根本无法测量策略效应**，
   把它们计入"均值"会稀释而非反映效应。
3. `sm05` 两臂同为 +0.2960——**那个增益来自持久化本身**（会话历史），与策略无关，
   是"持久化有用"的证据，不是"策略有用"的证据。
4. **native 面仍是"拉"面**：写入靠 agent 调用记忆工具，因此注入是稀疏事件（4/14）。
