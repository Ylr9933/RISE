# RSIMem：方案现状与新方向

> 本文档分三部分：**A** 记录原提案（保留原文），**B** 说明为什么废弃，**C** 待补：我们的新想法。
> B 中的每个数字都来自本仓库已跑出的实验，附文件或 commit 出处。

---

## A. 原提案（原文保留）

**标题：** RSIMem —— 面向 Agentic Memory 自进化的分析与评估框架

**摘要原文：**

> Memory self-improvement 被认为是实现长程 Agent 持续进化的重要途径，但现有工作通常关注如何更新 Memory，尚未系统回答什么样的反馈能够真正驱动 Memory 可靠、可归因且可泛化地改进。本文提出 RSIMem，一个面向 Agentic Memory 自进化的分析与评估框架。RSIMem 从 Memory lifecycle 出发，统一分析 semantic、episodic 和 procedural memory 在信息形成、持久化、检索、暴露和使用过程中的失败，并比较不同粒度的 outcome 与 process feedback 对后续 Memory 更新的支持能力。RSIMem 旨在为不同 Memory self-improvement 方法提供统一的证据抽取、失败归因和验证接口，从而研究在不更新基础模型参数的条件下，何种反馈足以支持 Memory 的递归自我改进。

**原主表（分层设计）：**

| Layer | Semantic Memory | Episodic Memory | Procedural Method | Semantic Near | Semantic Far | Episodic Near | Episodic Far | Procedural Near | Procedural Far | Proactive Near | Proactive Far | Overall Near | Overall Far |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L0 | AllMemoryOff | AllMemoryOff | AllMemoryOff | 0.3970 ± 0.0026 | 0.3943 ± 0.0000 | 0.3133 ± 0.0065 | 0.3083 ± 0.0109 | 0.3560 ± 0.0000 | 0.3560 ± 0.0000 | 0.2968 ± 0.0046 | 0.3060 ± 0.0000 | 0.3422 ± 0.0016 | 0.3493 ± 0.0013 |
| L1 | HermesNative | HermesNative | HermesNative | 0.8818 ± 0.0451 | 0.9125 ± 0.0816 | 0.5279 ± 0.0429 | 0.5093 ± 0.0506 | 0.5323 ± 0.0853 | 0.5306 ± 0.0678 | 0.6888 ± 0.0082 | 0.6896 ± 0.0177 | 0.6797 ± 0.0294 | 0.6677 ± 0.0336 |
| L1 | Mem0 | Hermes | Hermes | 0.9625 ± 0.0034 | 0.9681 ± 0.0098 | 0.5607 ± 0.0646 | 0.6066 ± 0.0080 | 0.5051 ± 0.0086 | 0.5074 ± 0.0098 | 0.6888 ± 0.0082 | 0.6983 ± 0.0164 | 0.6959 ± 0.0083 | 0.6869 ± 0.0081 |
| L2 | Mem0 + AdaMem | Hermes | Hermes | 0.9684 ± 0.0123 | 0.9693 ± 0.0167 | 0.5795 ± 0.0611 | 0.6063 ± 0.0147 | 0.5711 ± 0.0316 | 0.5376 ± 0.0574 | 0.6936 ± 0.0000 | 0.7077 ± 0.0000 | 0.7202 ± 0.0116 | 0.7010 ± 0.0222 |
| L2 | Hermes + AdaMem | Hermes | Hermes | — | — | — | — | — | — | — | — | — | — |
| L3 | Mem0 + AdaMem + RSIMem FeedBack | Hermes | Hermes | — | — | — | — | — | — | — | — | — | — |
| L3 | Hermes + AdaMem + RSIMem Feedback | Hermes | Hermes | — | — | — | — | — | — | — | — | — | — |

**原计划的分析实验一～五：**

1. **实验一**：验证不同 Memory 类型对信息持久化和组织形式的敏感程度不同，找到各自需要优化的维度。四种条件 `no_persistence` / `shortcut_current_input` / `wrong_mechanism` / `native_static`，已跑出结果：

   | Panel | no_persistence | shortcut_current_input | wrong_mechanism | native_static |
   | --- | --- | --- | --- | --- |
   | Semantic | 0.2800 ± 0.0000 | 0.3638 ± 0.0726 | 0.2838 ± 0.0175 | 0.4153 ± 0.0785 |
   | Episodic | 0.2756 ± 0.0494 | 0.3747 ± 0.0772 | 0.3565 ± 0.0553 | 0.5175 ± 0.0655 |
   | Procedural | 0.4776 ± 0.1990 | 0.5624 ± 0.2024 | 0.6450 ± 0.2543 | 0.6402 ± 0.2688 |
   | Overall | 0.3320 ± 0.1355 | 0.4195 ± 0.1475 | 0.3967 ± 0.2024 | 0.4981 ± 0.1768 |

   当时的结论：Episodic 对 Memory 最敏感，Semantic 依赖可持久访问，Procedural 主要依赖内容可见性而非载体。

2. **实验二**：定位 Memory 失败发生在生命周期的哪个环节（未产生候选 / 内容不完整 / 未写入 / 未检索 / 已检索未注入 / 已注入未使用 / 使用后错误）。
3. **实验三**：在不暴露 hidden answer、grader 或未来测试信息的条件下，Meta-Agent 需要什么粒度的反馈才能提出方向正确的 Memory update。
4. **实验四**：验证更新是否真正构成 recursive self-improvement，而非一次性修复或单轮偶然提升。
5. **实验五**：验证反馈与诊断层是否独立于某一种 Memory 类型或 self-improvement 方法。

---

## B. 为什么废弃这个想法

一句话：**这个设计无论跑出什么结果，都无法证明它的中心假设**——因为它的起点没有余量、它的尺子读不出刻度、它的对照条件在结构上缺失。

### B.1 假设本身没有被检验的余地：起点是生产级 harness

原主表里 `L1 HermesNative / Overall Near = 0.6797 ± 0.0294`，`L2 Mem0 + AdaMem = 0.7202 ± 0.0116`。也就是说**第一次打开 Memory 就把 Overall 从 0.3422 抬到 0.6797**，此后所有 Memory 方法（Mem0、AdaMem、RSIMem Feedback）的改进空间总共只有 **0.68 → 1.00 这 0.32**，而 Mem0→Mem0+AdaMem 只贡献了 **+0.0243**。

这不是我们的方法弱，这是**harness 已经完整**。hermes-agent 本身自带 memory / skills / session-search / toolsets，是生产级 agent。作为对照，我们读过的所有 harness 自进化论文，起点都是**人为设低的**：

| 工作 | 起点 H₀ | 原话 |
| --- | --- | --- |
| AHE | 单 shell 工具、无 middleware、无 skills、无 sub-agents | *"deliberately minimal"* |
| HarnessDev | minimal seed + 少量 case | *"starts from a minimal seed"* |
| TTHE | 标准 ReAct scaffold | *"a standard ReAct scaffold"* |
| HarnessX | 手写 base harness | *"Handcrafted base harness"* |
| SEAGym | ACE / TF-GRPO / AHE 原生 harness | V₀ = 37–40% |

**只有起点留了空缺，补全才有分可涨。** 我们的起点没留空缺。

### B.2 尺子读不出刻度：测量分辨率低于效应量

PAST-Bench 的 26 个 family 里，只有 **7 个是 memory 基底**（其余 skill=10、session_search=6、mixed=3）。而这 7 个里：

- **5 个 family 只有 2 个 evaluation episode**，每个 episode 值 0.5
- 2 个有 3 个，每个 0.33

**所以分数的量子就是 0.5，观测噪声 ±0.15 是结构性的，不是采样不够。**

实测结果（全部 n=1 family）：

| 实验 | 结果 |
| --- | --- |
| SM01 静态面，3 次重复 | `updated − root` = +0.16 / +0.14 / +0.10，均值 +0.1333 |
| SM01 原生面，3 次重复 | +0.02 / 0.00 / −0.152，均值 **−0.0440**（6 次里只有 1 次写出 `MEMORY.md`） |
| 7 个 SM family 原生面 | 0.00 / −0.10 / 0.00 / −0.06 / 0.00 / −0.093 / −0.16 |
| 隔离实验（两臂共用一个冻结前缀） | eval_far 1.00 vs 0.40，delta **+0.30** —— 后证明是单样本抽样 |

**同一个 family 的符号在重复之间会翻转**（+0.16 对 −0.152）。这不是噪声大，这是**信号不存在**。

作为对照，RRSI 能在 Terminal-Bench 2.1 上报告 `delta = 0.017`，是因为它有 **89 task × k=2 = 178 trials**。我们最弱的 family 只有 2 个。**178 对 2。**

### B.3 最致命的一条：旧设计没有 counterfactual，无法区分「补全」和「RSI」

这是废弃它的**真正原因**，前两条只是让它测不出来，这一条让它**即使测出来也无法解释**。

旧设计的中心主张是「何种反馈足以支持 Memory 的递归自我改进」。但整张主表和五个分析实验里，**没有任何一个条件能把「改进」分解成**：

- **(i) 补全**：把 harness 本来就缺的组件补上 → 有界、一次性、可被文献预测
- **(ii) RSI**：改进搜索过程本身 → 检查的是"怎么找下一个改动"

实验一最接近，但它的四种条件（`no_persistence` / `shortcut_current_input` / `wrong_mechanism` / `native_static`）测的是**信息可见性和载体的作用**——那是"Memory 有没有用"，不是"增益是新发现的还是本来就会的"。实验四说"验证是否真正构成 recursive self-improvement"，但判据只是"多轮中持续产生新的、可验证的改进"——**而衰减的补全在其上限之前也完全符合这句话**。

所以结论是：**这个设计不可能产生一个可证伪的中心结论。** 跑出正结果无法区别于补全，跑出零结果无法区分于测量不足。

### B.4 顺带暴露：我们对"新颖性"的定义是空的

原设计里没有定义"新颖"。而我们去读了 RRSI 的代码，它的 novelty 定义是（`rrsi/components.py: novelty`）：

> 从未出现在获胜编辑里的结构性组件类型（`K_str = client_tool, skill, memory, subagent`）

**这是"我们的搜索没试过"，不是"文献里没有"。** 现有工作全都只有前者，然后用后者的语言写结果。这个混淆本身值得单独处理（见 C）。

### B.5 一个反向证据：弱起点的大增益是补全的标志，不是 RSI 的标志

RRSI 论文表 3（同一套方法，只换 frozen policy）：

| Policy | Terminal-Bench 2.1 (Evolve) | SWE-bench Verified (OOD) |
| --- | --- | --- |
| Claude Opus 4.8 | 74.2 → 80.2（**+6.0**） | 82.0 → 83.8（+1.8） |
| Gemini 3.5 Flash | 64.6 → 78.7（**+14.1**） | 76.8 → 79.0（+2.2） |

**弱模型收益是强模型的 2.4 倍。** H₀ 越弱 → 缺的越多 → 可补的越多。这与 B.1 的推断一致，并且说明：**"起点是弱模型"这种设定本身就在制造补全效应**，而不是在制造 RSI。

---

## C. 新想法（待补）

### C.1 一句话

<!-- 待填写 -->

### C.2 为什么这个方向值得做

<!-- 待填写：现有工作缺什么 -->

### C.3 怎么做

<!-- 待填写：benchmark / baseline / 判据 -->

### C.4 预期结论与失败条件

<!-- 待填写：什么结果算支持，什么结果算推翻 -->

---

## 附录：旧方案遗留的可复用资产

废弃的是**问题**，不是代码。以下在 RSIMem 仓库里已经做完并带测试，换问题后仍然可用：

| 资产 | 位置 | 为什么还能用 |
| --- | --- | --- |
| 成对持久化协议 | `src/rsimem/evaluation/acceptance.py`（`PAIRED_PERSISTENCE_VARIANTS`） | 同前缀对照的跑法与上门检查已经修好，是任何"增益归因"实验的骨架 |
| Token 记账规则 | `benchmarks/past-bench/src/past_bench/runner/agent_orchestrator.py` | 只对 `status == "success"` 的调用计 usage，重试不再污染完整性 |
| 证据平面隔离 | `src/rsimem/memory/evidence_planes.py` | 禁止 `score`/`answer`/`grader` 等键进入 agent 可见面，是"不泄漏"类实验的现成保证 |
| 槽位架构与边界测试 | `tests/quality/test_architecture_boundaries.py` | benchmark × host × method 三槽位正交，换 benchmark 或换 host 是槽位内操作 |
| 失败原因结构化 | `src/rsimem/memory/ingestion.py` | `reason_code=policy_exception_<type>`，不含异常文本，可直接做失败模式统计 |

RRSI 侧已经验证通过的部分见 `docs/`（复现可行性：代码 Apache 2.0 可获取、harbor 0.1.45 已装、模型替换实测通过）。
