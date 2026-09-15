# RSIMem 下一阶段 Checklist

最后更新：2026-09-15
状态：`Stage 4A component-aware substrate 已完成并通过 provider-free 验证；Stage 4B native hook、独立 adapter/audit 已完成。实际 smoke 的最终状态以 docs/hermes_native_adamem_smoke_20260914.md 的 accepted batch audit 为准；它是代码路径验证，不构成主表或正式效果结论。`

输入边界：自 2026-09-15 起，updater 只接收**纯 trajectory**（`messages` /
`tool_calls` / `visible_output`），不含 RSIMem instrumentation 与 outcome；新的 B2
run 标识为 `trajectory_only`。详见下文「输入侧契约」。

## 已完成基线

- [x] 完成 runtime、memory surface、lifecycle hook 与 evidence contract 的代码重构和冻结。
- [x] 冻结 `AllMemoryOff`、`HermesNative`、`Mem0Static` 三组静态 baseline。
- [x] 完成 `Mem0Static (B0)` 与 `Mem0 + AdaMem full trajectory (B2)` 的 26-family、3-replicate 对照。
- [x] 完成该 Mem0/AdaMem 对照的轨迹审计与 harmful-update 分析。

上述结果是后续设计输入；当前阶段不重跑或修改它们。正式主表见
`docs/current_experiment_results.md`。

注意：上述 B0/B2 是 **2026-09-15 之前**冻结的 **`full_trajectory`** 协议产物
（当时 updater 还会收到 memory operation 记录），代码 revision 为 `2dec367`。
它仍是有效的冻结结果，但**不可与新的 `trajectory_only` run 混算**，也不能用
新版 `adamem_validation_audit` 重验（该审计已切换期望值，属有意的 fail-closed）。
若需重跑，按 输入侧契约 的新输入边界执行，并使用新的 output root。

## 核心原则

RSIMem 不把 `semantic / episodic / procedural` 当作 RSI 的唯一优化目标分类。
它们描述 memory kind；RSI 真正优化的是 memory lifecycle 中的具体 component。两者
正交：一个 component 可以作用于一个或多个 memory kind。

本阶段优先完成 `extraction` 与 `persistence` 的运行、观测和静态可执行策略；其余
四类只建立统一薄层适配。之后每种 RSI 方法只需声明它优化哪个 component、可修改什么
policy，以及何时更新。

```text
component runtime / hook / evidence / static policy
    -> method-specific update operator
    -> update-or-abstain
    -> versioned policy binding
    -> N+1 validation
```

不得把“已有 hook 或 evidence 文件”表述为“该 component 已经有可学习 RSI 方法”。

## 输入侧契约（2026-09-15 起生效）

这一节定义**主实验与后续所有 RSI 实验**的输入边界。它约束的是“方法能看到什么”，
不是“方法该怎么改”。

- **RSIMem 只做输入侧收窄**：决定喂给方法的证据；**不约束方法的输出算子**
  （不规定 patch 粒度、不规定更新格式、不要求增量）。约束输出等于修改了方法本身，
  会使“方法在收窄输入后是否**自发**收窄搜索空间”这一假设无法检验。
- **updater 的输入 = 纯 trajectory**：只有 `messages`、`tool_calls`、`visible_output`。
  **不提供** RSIMem instrumentation（memory operation 记录、hook 事件、state 摘要）
  与 outcome。
- **理由**：方法只应看到“它原本跑这个 task 时能看到的东西”。否则与其原始论文设置
  不可比，且“输入收窄是否有用”会与“我们多给了信息”混淆。
- **落盘标识**：B2 新 run 的 `run_manifest.feedback_view` 为 **`trajectory_only`**；
  2026-09-15 之前冻结的 run 为 `full_trajectory`（当时 updater 还会收到 memory
  operation 记录）。`full_trajectory` 仅保留为**只读兼容**，`build_pure_process_feedback`
  对非 `TRAJECTORY_ONLY` 视图 **fail-closed**，因此新 run 不可能再被标成
  `full_trajectory`。**两代 artifact 不得混入同一 aggregate。**
- **实现位置**：`experiments/adamem/adamem_runtime.py::build_pure_process_feedback`；
  视图枚举在 `src/rsimem/memory_systems/semantic/mem0_flat/adamem_adapter.py`。

## Component Matrix

| Component | 关注的问题 | 当前状态 | Stage 4A 目标 |
| --- | --- | --- | --- |
| Extraction / Formation | 什么信息形成候选 memory | AdaMem/Mem0 已可执行且可更新 | 完整 contract、静态 policy、binding 与 updater 接口 |
| Persistence / Write / Update | 如何 add、merge、overwrite、expire、delete | semantic mutation/runtime 已可执行 | 完整 contract、静态 policy、binding 与 audit |
| Organization / Consolidation | 如何去重、摘要、索引、压缩、evict | 有零散 utility/candidate 原语 | 薄层 identity、hook、evidence、capability 与 fail-closed guard |
| Retrieval / Routing | 何时检索、检索何种 source、如何排序 | adapter/query/retrieval evidence 已存在 | 薄层 identity、hook、evidence、capability 与 fail-closed guard |
| Exposure / Injection | 检索结果是否、何时、以何种形式进入 context | injection evidence 与 deterministic policy 已存在 | 薄层 identity、hook、evidence、capability 与 fail-closed guard |
| Use / Execution | agent 如何验证、采用或拒绝 memory 并采取行动 | use/outcome attribution 已存在 | 薄层 identity、hook、evidence、capability 与 fail-closed guard |

`semantic / episodic / procedural / profile` 继续由 runtime surface policy 管理；每个
component policy 必须显式声明它可作用的 memory kind 和 surface，不能通过 family 标签
隐式扩权。

## Stage 4A：Component-Aware Runtime Substrate

目标：把现有分散的 lifecycle、adapter 和 policy 原语收敛成 component-aware 的统一
运行时边界。此阶段交付的是 `extraction + persistence` 的可执行、可审计静态 policy
substrate，以及其余四类 component 的统一薄层适配；不是六个新的 RSI 方法。

### 1. Taxonomy 与通用 contract

- [x] 定义 canonical `MemoryComponent` taxonomy：`extraction`、`persistence`、
  `organization`、`retrieval`、`exposure`、`use`；文档中统一使用这六个名称。
- [x] 为 `extraction` 与 `persistence` 定义完整稳定 policy contract：policy
  ID/version、owner memory kind、允许 operation、输入 evidence schema、静态 decision、
  binding receipt 和 abstain / not-applicable 状态。
- [x] 为 organization、retrieval、exposure、use 定义轻量 component envelope：稳定的
  component ID、owner memory kind、触发 hook、evidence schema、capability 与
  not-applicable / fail-closed 状态；暂不固定其最终 policy / patch schema。
- [x] 定义 `ComponentCapability` registry，声明每个 backend / method 支持哪些
  `component × memory kind`，而不是只声明 memory kind。
- [x] 明确 component 与 lifecycle stage 的映射：formation、persistence、
  organization、retrieval、exposure、use、outcome。
- [x] 定义跨 component dependency direction；例如 extraction 可生成 candidate，
  persistence 可提交 mutation，但 retrieval / exposure 不得反向改写 memory。
- [x] 定义统一的 version lineage、policy binding 和 `update-or-abstain` receipt
  schema，供后续 AdaMem 和其他 RSI 方法复用。

### 2. Hook 与证据边界

- [x] 每个 component 在执行时输出 typed、content-safe evidence，并严格关联
  run、episode、memory kind、operation、policy version（若存在）和 result。
- [x] 区分 `not_triggered`、`not_applicable`、`abstained`、`rejected`、`executed`
  和 `failed`，不能将“没有日志”视为“没有操作”。
- [x] 保持 updater evidence boundary：禁止 hidden grader score、gold answer、future
  evaluation answer 和不应暴露的 memory text 进入 feedback payload。
- [x] 明确 component-level outcome 只能使用 deployment-visible signal；正式效果仍
  通过独立 N+1 evaluation 测量。
- [x] 增加 component-level identity / leakage / unauthorized-surface audit。

### 3. Extraction 与 Persistence 的完整 policy substrate

- [x] Extraction：冻结当前 root extraction policy，并以 versioned artifact 绑定到
  semantic formation。
- [x] Persistence：实现或收敛静态 add / merge / overwrite / expiry / delete policy；
  不允许无 policy receipt 的 mutation。
- [x] 明确 extraction 与 persistence 的依赖方向：extraction 只能产生 candidate /
  proposal，persistence 才能产生实际 mutation；任何 bypass 都必须被 audit 拒绝。
- [x] 两个 reference policy 必须明确可作用的 memory kind；暂不支持的
  `component × kind` 必须 fail closed，而不是伪造通用实现。

### 4. 其余四类 component 的薄层适配

- [x] Organization：收敛现有 utility / candidate 原语为统一的 component hook 和
  evidence；只声明当前是否有 backend capability，不实现 consolidation learner、
  LLM summary 或 adaptive eviction。
- [x] Retrieval：收敛已有 query / retrieval / route evidence，记录 source、query
  identity、rank 与 selected artifact IDs；不在本阶段固定 query 或 ranking policy。
- [x] Exposure：收敛已有 injection evidence，记录候选、decision、位置、预算与
  rendering identity；不在本阶段固定 injection policy。
- [x] Use：收敛已有 use / outcome attribution，记录 adopted / verified / rejected
  关系；不在本阶段修改 agent action policy 或定义 use learner。
- [x] 四类薄层均支持统一 `not_applicable` / fail-closed 表达；不得把 observation
  adapter 伪装成可更新的 policy component。

### 5. Runtime integration 与测试

- [x] 将已有 policy、adapter、hook 与 audit 代码迁移或包装到稳定 component
  boundary；不复制已有 Mem0 / Hermes 逻辑，不做无关重构。
- [x] 为 extraction / persistence 编写完整 focused deterministic tests：contract、
  binding、policy lineage、mutation guard、not-applicable、fail-closed 与 evidence
  identity。
- [x] 为其余四类 component 编写薄层 deterministic tests：hook、evidence identity、
  capability、not-applicable 与 fail-closed。
- [x] 为 `semantic / episodic / procedural` 三个 surface 各建立至少一个
  component interaction fixture，覆盖跨 surface 禁止写入。
- [x] 验证 component policy 不改变 task prompt、base model、grader、future episode
  或未声明的 memory surface。
- [x] 运行 `python -m compileall -q src experiments`、相关 pytest、architecture
  audit、`git diff --check` 和 provider-free manifest/materialization dry run。

### Stage 4A 验收门

只有以下条件全部满足，才开始 method-specific adapter：

- extraction / persistence 都有 canonical contract、runtime hook、content-safe evidence
  和静态 reference policy；其余四类均有统一薄层 envelope，以及显式
  `not_applicable` / fail-closed 状态；
- policy binding、version lineage、operation identity 与跨 component guard 可审计；
- runtime 仍能严格区分 memory kind 与 component，且不会因 family label 隐式开启
  未声明能力；
- 静态 substrate 不引入新的模型调用、任务语义、hidden evaluation 信息或未授权
  memory mutation；
- focused tests、architecture audit 和 provider-free checks 全部通过。

## Stage 4B：HermesNative + AdaMem Adapter

目标：在 Stage 4A substrate 上，把 AdaMem 作为第一个 method-specific updater 接入。

### 1. 固定实验定义

```text
B0: HermesNative static reference policies
B2: HermesNative + AdaMem (condition name keeps the historical
    "full trajectory" label; the active updater input is now the
    pure-trajectory view -- see 输入侧契约)

AdaMem target component: extraction / write control
AdaMem target memory kind: semantic
AdaMem patch space: versioned Hermes semantic extraction policy only
```

- [x] 先确认 Hermes semantic formation 是否存在真实、最小、可审计的 policy hook。
  若只能通过 Mem0-flat extractor 实现，则不得命名为 `HermesNative + AdaMem`，而应
  诚实命名为 component adapter / hybrid condition。
- [x] 复用 AdaMem 的 policy shape、feedback view、patch semantics、update-or-abstain
  和 receipt contract；不复用 Mem0-specific prompt、collection、writer 或 retrieval
  实现。
- [x] B2 只允许修改 `semantic × extraction`；episodic、procedural、profile、
  retrieval、exposure、task prompt、base model 和 evaluation protocol 保持固定。
- [x] 更新节奏固定：每个 `family × replicate` 在预声明 `learn` cutover 后最多尝试
  一次 update；更新或 abstain 后固定 policy 作用于 suffix，不在 episode / tool call
  / suffix 内重复更新。

### 2. Adapter、manifest 与 audit

- [x] 建立独立 Hermes/AdaMem manifest、launcher、policy binding 和 audit；不得覆盖
  Mem0/AdaMem artifact。
- [x] manifest 明确记录 component target、memory kind、patch space、surface policy、
  update budget、cutover、policy root 与 output identity。
- [x] audit 验证 updated policy 仅绑定 semantic extraction；其他 component 和
  surface 不得发生 policy mutation。
- [x] audit 验证 B0/B2 除 feedback/update 外，task、fixture、model、temperature、
  budget、registry、code revision 和 static reference policies 一致。
- [x] 为 root / updated / no-update / invalid patch / wrong-component binding /
  unauthorized-surface mutation 增加 focused tests。

### 3. Smoke 与决策

- [x] 运行 Semantic、Episodic、Procedural、Proactive retrieval 四类 representative
  smoke；每个都有 accepted prefix/suffix、完整 usage、policy receipt、binding 和
  component audit。
- [x] 对 EP/PC/PG smoke，确认 AdaMem 可观察到其他 component 的 evidence，但对
  `semantic × extraction` 不匹配的 failure 输出 `not_applicable` 或 abstain，而不是
  用 semantic patch 代偿。
- [x] 记录 update / abstain / not-applicable，不把 smoke 分数当作效果结论。

### Stage 4B 验收门

- [x] Hermes semantic extraction hook 的原生性与 policy effect 可审计复现；
- [x] B0/B2 的 component target、surface、fixture、model 和 evidence boundary 无漂移；
- [x] 四类 smoke 通过 accepted、usage、identity、binding 和 fail-closed audit；
- [ ] 形成可提交冻结 revision 后，再人工确认是否启动完整 26-family、3-replicate 实验。

## 明确不在当前阶段执行

- [ ] 不在 Stage 4A 中实现六个 adaptive / RSI learner。
- [ ] 不在 Stage 4B 验收前启动 HermesNative + AdaMem 的完整 26-family provider run。
- [ ] 不实现 episodic-specific、procedural-specific 或 retrieval-specific RSI 方法。
- [ ] 不实现或运行 RSIMem-enhanced feedback。
- [ ] 不重跑已冻结的 AllMemoryOff、HermesNative、Mem0Static 或 Mem0 + AdaMem 结果。

## Stage 5：历史实验协议退役与 Active Experiment 收敛

前置条件：Stage 4A/4B 的验收门全部通过，并冻结可提交 revision。此阶段在启动
HermesNative + AdaMem 完整 provider run 前执行，以一次独立的清理提交收敛运行面。
不重写历史结果或已冻结 artifact；但同步清理其可执行测试、当前态说明和已失效的协议
文档。仅保留具有结果溯源价值的 archive 记录，并明确其已退役、不可作为当前协议。

### 1. 旧 AdaMem 协议清理

- [x] 退役早期单-family `B0/B1/B2` 对照的聚合与 smoke：删除
   `experiments/adamem/adamem_batch_aggregate.py` 与
   `experiments/adamem/adamem_smoke_audit.py`，以及仅覆盖这些旧路径的测试。
- [x] 将当前仍在使用的 `adamem_batch_launcher.py` 和 `adamem_batch_audit.py` 提取或改名为
   不带 B1/历史协议语义的通用 replicate batch runner / audit；迁移
   `adamem_validation_*`、Hermes smoke 对它们的调用后，再删除旧命名、兼容分支与
   B1 专用统计。
- [x] 确认 26-family formal manifest 已无需重新通过 screening 生成后，删除
   `adamem_screening_launcher.py`、`adamem_formal_launcher.py`，并移除它们对应的旧
   screening/precovered SM01 文档引用与测试。
- [x] 删除 `experiments/adamem/adamem_adapter.py` 转发兼容层；AdaMem 的唯一生产实现保留在
   `rsimem.memory_systems.semantic.mem0_flat.adamem_adapter`，Hermes 适配保留在
   `rsimem.memory_systems.semantic.hermes_adamem_policy`。

### 2. Legacy 协议清理

- [x] 删除 `experiments/legacy/sensitivity/` 的五条件 sensitivity/oracle shortcut 协议，
   包括 `type_matched_oracle`、`shortcut_current_input`、`wrong_mechanism`、旧
   `no_persistence`、oracle seed registry、旧 PAST sensitivity launcher 和 static utility
   分析；历史结果仅保留在 `docs/archive/`。
- [x] 删除 `experiments/legacy/adaptive/`、`experiments/legacy/extraction/` 和
   `experiments/legacy/native/` 的旧 optimizer、matched validation、native attribution /
   repair / scheduler 协议。删除前必须完成 import reachability audit，确认当前 Hermes
   runtime、AdaMem adapter 和 component substrate 未复用其中实现。

### 3. 测试面清理

- [x] 删除 `tests/legacy/` 及仅覆盖 B1、sensitivity/oracle shortcut、旧 adaptive /
  extraction optimizer、native attribution / repair / scheduler 的测试 fixture、helper 和
  snapshot；不得为了保留旧测试而继续保留 production compatibility shim。
- [x] 迁移仍覆盖当前 Base Memory、Mem0 + AdaMem、HermesNative + AdaMem 或 component
  substrate 的有效断言到对应 active test 目录；每个迁移测试必须去除旧 protocol 名称、
  B1 假设、oracle seed 和 legacy import。
- [x] 清理 `tests/conftest.py` 中仅服务于 legacy 裸 helper import 的 `sys.path` 兼容逻辑，
  并更新 `tests/README.md`，使目录只描述 active architecture responsibility。

### 4. 文档与命令面清理

- [x] 删除对应 `src/rsimem/cli/` legacy forwarding wrapper、`pyproject.toml` console script
   与 legacy package 声明；安装后的命令列表只暴露 active experiment 与通用质量工具。
- [x] 清理或重写当前态文档中将旧 B0/B1/B2、screening、sensitivity/oracle shortcut、
  adaptive/extraction optimizer 或 native attribution 表述为可执行主线的内容，包括
  `docs/README.md`、`docs/progress.md`、`docs/main_table.md`、实验与架构说明。
- [x] 对 `docs/archive/` 做逐文件分类：保留支撑已冻结结果溯源的记录，并加注
  `historical / retired / not current protocol`；删除重复、无结果价值、仅描述已删除操作步骤
  或包含失效命令的旧草稿。archive 不得再被 current README、checklist 或命令说明链接为
  当前执行入口。
- [x] 更新 `experiments/README.md`、架构/可达性审计文档和测试目录说明，使可执行实验面
  仅保留 Base Memory、Mem0 + AdaMem、HermesNative + AdaMem 与后续 RSIMem；文档中的
  示例命令必须可在清理后的仓库运行。

### 5. 收尾与验收

- [x] 清理后执行完整 `pytest`、`python -m compileall -q src experiments`、架构/import-cycle
   audit、`git diff --check` 与当前 manifest/provider-free materialization dry run。

### Stage 5 验收门

- [x] 不存在可执行的 sensitivity/oracle shortcut、旧 B1 或 legacy optimizer/attribution
  实验入口；历史证据仅作为只读 archive 保留。
- [x] 当前运行面仅包含 Base Memory、Mem0 + AdaMem、HermesNative + AdaMem 和后续
  RSIMem；所有 active import 都不依赖 `experiments.legacy`。
- [x] 测试收集结果不再包含 legacy protocol，所有保留测试均能映射到 active runtime、
  experiment 或质量门；无 legacy path compatibility injection。
- [x] 当前态文档、README、命令帮助和 package metadata 均不再将退役协议描述为可执行入口；
  archive 只承担历史溯源，不承担操作指南。
- [x] 完整测试、静态检查与 provider-free dry run 通过。

## Stage 6：HermesNative + AdaMem 完整 26-family 对照与轨迹审计

### 1. 准备与 representative provider smoke

前置条件：Stage 4B 与 Stage 5 验收门均已通过，并存在对应的 commit、测试报告和
provider-free artifact；不得以“代码已写完”替代验收证据。

- [x] Hermes semantic extraction hook 已在独立 B0/B2 audit 中复现：B2 的 updated /
  no-update policy 都只能绑定 `semantic × extraction`，而 episodic、procedural、profile、
  retrieval、exposure 及 task prompt 均无 mutation receipt 或未授权 surface event。
- [x] 冻结并 provider-free materialize 26-family manifest：family 集合恰为冻结的 26 个 family，
  每个 family 均有唯一 learn cutover；B0/B2 的 fixture digest、task order、model、
  temperature、token/update budget、grader、registry、code revision 和 surface policy 一致。
- [x] provider preflight 已通过：base model 与 meta-agent model 均可在目标 base URL
  成功完成最小请求；认证、模型路由、usage accounting、重试上限和端口隔离均可用；不得
  因连续 5xx、缺少模型 channel、usage 不完整或请求配置漂移启动全量实验。
- [x] 四类 representative provider smoke（Semantic、Episodic、Procedural、Proactive
  retrieval）均有 B0/B2 各 3 个 accepted replicate。每个 replicate 必须具有完整
  prefix/suffix usage、policy receipt、binding、component audit 与 isolated state/trace/
  artifact/collection/port identity。
- [x] EP/PC/PG smoke 的 AdaMem 结果明确为 `not_applicable` 或 `abstain`，或在 semantic
  extraction 的声明 patch space 内更新；不得用 semantic patch、跨 surface write 或隐式
  retrieval/exposure 改动代偿非 semantic-extraction failure。
- [x] smoke 仅作为运行可用性证据，不依据 smoke 分数选择 family、修改 policy、替换模型、
  调整 cutover 或改变正式协议。所有 failed attempt 单独保留，不得进入 full-run aggregate。

**⚠️ 输入协议分界（2026-09-15）**：上述 `[x]` 的 smoke 证据产出于 2026-09-15 **之前**，
其 B2 `feedback_view` 为 `full_trajectory`（updater 还会收到 memory operation 记录）。
此后新跑的 smoke（含 stable-route retry 系列）使用 `trajectory_only`，输入不含
RSIMem instrumentation 与 outcome。**两者不是同一输入协议**：

- 新 smoke 通过时，必须单独记录其 revision、manifest 与 output root，**不得表述为
  “§1 的 smoke 又跑了一遍”**；
- 新 smoke 的结论不得覆盖 §1 既有 accepted 证据；两批 artifact **不得混入同一
  aggregate**；
- 若 §1 的 smoke 需要在当前代码上复现，应以 `trajectory_only` **重跑并另行记录**，
  而不是把旧 artifact 重新标注；
- 记录 smoke 结论时必须同时写明其 `feedback_view` 与 revision。

### 2. 全量运行准入门

以下全部通过，才允许启动完整的 `26-family × 3-replicate × B0/B2` provider run：

- [x] 第 1 节的 Hermes hook audit、冻结 manifest、provider preflight 与四类 smoke 均已 accepted，
  且每项 artifact 可定位、可复读。
- [x] smoke 的 B0/B2 matched audit 未发现 fixture、code revision、surface policy、policy
  binding、usage 或 replicate isolation 漂移。
- [x] 已冻结 full-run 的输出根目录与命名规则；它不能覆盖 Mem0/AdaMem、Base Memory、smoke
  或任一失败 attempt 的既有 artifact。
- [x] 已记录 failed-attempt 排除规则、accepted aggregate 输入规则和停止条件；provider 再次出现
  连续 5xx、模型 channel 缺失、usage 不完整或协议漂移时，停止当前 batch 而非静默重试或替换配置。

### 3. 使用便宜api运行完整 26-family 对照与轨迹审计

正式聚合器已准备好：`experiments/adamem/hermes_native_formal_aggregate.py` 会先按
`family × replicate` 做 matched audit，再为每个 replicate 计算跨 26 family 的 macro，
最后只对三个 replicate 计算 mean/std；在 provider full run 完成前不生成正式 aggregate。

- [ ] 通过 smoke 后运行完整 26-family、3-replicate provider 对照；失败 attempt 保留
  provenance，但不得混入 accepted aggregate。
- [ ] 每个 B2 run 的 `run_manifest.feedback_view` 必须为 `trajectory_only`，且 code
  revision 与冻结 manifest 一致。若出现 `full_trajectory` 或其它值，说明混入了旧
  revision 的 artifact，必须隔离而不是聚合（见 输入侧契约）。
- [ ] 对每个 family 完成 B0/B2 matched audit，验证 fixture、code revision、surface policy、
  policy lineage、component target、usage complete 与 replicate isolation 无漂移。
- [ ] 聚合正式结果，以 replicate 而非 family 计算不确定性；同时报告 update / abstain /
  not_applicable 分布与成本。
- [ ] 读取冻结 artifact 完成 trajectory / harmful-update 审计，不修改 formal aggregate，
  并形成后续 RSIMem feedback design 的证据输入。

### Stage 6 验收门

- [ ] 两个条件均完成 26-family、3-replicate 的 accepted matched evidence，且所有结果
  可由 frozen manifest 和原始 artifact 复算。
- [ ] HermesNative + AdaMem 的实验结论与更新覆盖范围、失败模式和成本边界一致；未将
  family 波动误报为 replicate 不确定性。
- [ ] 形成可进入 RSIMem structured feedback 对照的冻结 baseline revision。

## 更远期路线

1. 按其他 RSI 方法的真实 target component，逐步接入 consolidation、retrieval、
   exposure 或 procedural execution updater。
2. 汇总不同 `method × component × memory kind` 的 failure evidence、update / abstain
   与 harmful-update 模式。
3. 基于该 substrate 实现 RSIMem structured feedback，并在相同 component patch space
   下比较原始 trajectory feedback 与 RSIMem feedback。

### 输入侧统一（做分析实验前的必要前置）

输入粒度的正式轴已经存在于代码里，但**未接线**：

```text
benchmarks/past/adapter_contracts.py
  F0 = {}                                              # 无反馈
  F1 = {terminal_outcome}                              # 纯 outcome 反馈
  F2 = {terminal_outcome, trajectory}                  # outcome + 原始轨迹
  F3 = {terminal_outcome, trajectory, canonical_events}       # + 过程事件
  F4 = {..., provenance_joins}                         # + 归因 join  ← RSIMem 贡献所在
  F5 = {..., counterfactual_replay}
```

- [ ] 把 live 路径从方法私有的 `AdaMemFeedbackView` 切到 `FeedbackCondition` F0–F5，
      由 `MethodCapabilities.required_feedback` 声明方法可消费的档位。
- [ ] 把 `build_pure_process_feedback` 从 `experiments/adamem/adamem_runtime.py`
      提到**中立层**（`src/rsimem/memory/` 提纯通道值 → `benchmarks/past/` 用
      `FeedbackView` 校验 → 方法 adapter 包装成自己的请求形状），否则第二个方法只能
      复制或反向依赖 AdaMem 协议。
- [ ] 如需 outcome 档，从 prefix trace 的 `trace_end.passed` / `failure_modes` 取，
      并映射到非禁词的字段名（`_FORBIDDEN_KEYS` 禁止 `score`/`task_score`/`grader` 等）。
- [ ] **注意**：主实验的“纯 trajectory、无 outcome”**不对应任何一档**（F1/F2 都以
      `terminal_outcome` 打头）。统一时不得把主实验误标为 F2。
- [ ] **注意**：`FULL_TRAJECTORY` 的历史语义（含 memory operation 记录）不得追溯修改；
      新档位以新增条件引入，保证已冻结 run 的 `request_digest` 仍可比。

### 假设检验（不是实现目标）

“收窄输入之后，方法是否**自发**收窄了搜索空间、从而做出更精确的 policy 修改”是一个
**待检验的假设**。度量必须只读观测方法自己的产出，不得干预其算子：

- 自变量：输入档位（例如 F1 vs F2 vs F3 vs F4），其余全部固定；
- 输出侧只读指标：policy artifact 的前后变化幅度、更新引用证据的密度、
  是否只落在 evidence 支持的表面上、update precision 与 harmful-update rate。

（可与“更远期路线”第 3 条合并；本项仅界定度量口径。）
