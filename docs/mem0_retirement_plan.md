# ⛔ SUPERSEDED — 2026-09-16：不要按本文执行「退役/删除」

本文的前提是错的，已被实测推翻，**保留仅为历史记录**。

**实测结论**：`mem0_flat` 那套（现 `memory_systems/static_writeback/`）**不是**已退役的
并行路线，而是 `semantic_writeback_mode="static"` 的**唯一实现**，而 `static` 是
`benchmarks/past-bench/src/past_bench/runner/self_evolve.py:150` 允许的唯一非 `disabled`
写入模式，bridge (`hermes_past_bridge.py:411-412`) 还要求它只在 `native+ledger` 下运行——
**它就是我们仪器的写入机制**。见证链：
`self_evolve.py:170`（static ⇒ 设 `adamem_policy_path`）→ `hermes_past_bridge.py:431/519/535`
→ `memory/live_writeback.py:699-776`（`FrozenUtilityGate` / `StaticPromptAdapter` /
`StaticSemanticPolicy`）。**删掉它 = 删掉仪器的一种受支持配置。**

**实际做法改为「删语义、不删代码」**，已完成：
- `a815ea3` 结构去 kind 化：`memory_systems/{semantic,episodic,procedural}/` 三个目录消失，
  改为按系统组织（`hermes_native/`、`static_writeback/`、`adamem/`）；
- `45cbf48` 标识符去 mem0：`Mem0Flat*`→`Static*`、`FrozenMem0*`→`Frozen*`、
  `bind_to_mem0_flat`→`bind_to_static_writeback` 等；
- `453fe83` 线上值中立化（`mem0-flat.semantic.extraction`→`static-writeback...` 等，含一个
  临时兼容窗口）；
- `1d4e848` 兼容窗口按指示关闭，并新增常驻守卫测试：`src/rsimem` 内不得再出现
  `mem0-flat` / `mem0_flat`。

**唯一保留的 mem0 字样**是真实的第三方归属，不得删：`static_writeback/prompts.py` 的
`MEMBASE_*`（`zjunlp/MemBase`，MIT，commit `d2aca6c`，路径
`membase/baselines/mem0/configs/prompts.py`）与 `STATIC_WRITEBACK_EXTRACTION_ROOT_SOURCE =
"pinned-membase-mem0-root"`——提示词文本改编自 MemBase 的 mem0 baseline，**实现是我们自己的**。

---

# Mem0 退役计划与分层架构（Mem0 Retirement Plan）

Status: `plan; 用户 2026-09-16 提出"用 Hermes memory 作 baseline、删掉 Mem0 历史代码"`
Date: `2026-09-16`
依据：全仓库依赖图实测（本文件所有结论均可用所列命令复现）。

---

## 0. 结论先行

1. **战略方向对**：单一记忆基底（Hermes native memory）+ 上面的 RSI 层 + 我们的层。
   **纯记忆方法（mem0 等）不再作为实验臂** —— 它们不回答我们的问题。
2. **但"删 Mem0 历史代码"有一个陷阱**：`mem0_flat` **不是 Mem0 基线，而是承重墙**。
   它与 Mem0 产品无关，且被**原生路线**和**核心 memory 模块**同时依赖。
3. **建议：概念上立即退役，代码上推迟到 deadline 后。** 删除不产出论文价值，
   但有一次横跨 `src/rsimem/memory/`（主线区域）的回归风险。

---

## 1. 陷阱：`mem0_flat` 的真实身份

**全仓库没有任何一处依赖真正的 Mem0 产品包**（可复现）：

```bash
grep -rn "^import mem0\|^from mem0" --include=*.py src/ experiments/ tests/   # → 空
```

`mem0_flat` 是一个**历史命名**，指"以扁平语义记忆为后端的 AdaMem 实现"。
它的依赖方分成两类，**处置完全不同**：

| 部件 | 依赖方 | 性质 | 处置 |
| --- | --- | --- | --- |
| `adamem_adapter.py` | `semantic/hermes_adamem_policy.py:11`（`AdaMemPolicy`）、`experiments/adamem/adamem_launcher.py`、`adamem_runtime.py` | **两条路线共用** | ⛔ **必须保留** |
| `policy.py`（52 KB） | `memory/semantic_loop.py:27`、`memory/live_writeback.py:60`、`memory/extraction_projection.py:36`、`memory/pure_extraction.py:1512` | flat 写入路径 | ⚠️ 需协调重构 |
| `prompt_adapter.py` / `prompts.py` / `utility_gate.py` | `memory/live_writeback.py:64-69`、`memory/extraction_validation_runtime.py:30`、`memory/adaptive_mem0_binding.py:8`、`hosts/hermes/hermes_past_bridge.py:137` | flat 写入路径 | ⚠️ 需协调重构 |
| `__init__.py` | `semantic/__init__.py:3`、`extraction_validation_runtime.py`、`hermes_past_bridge.py` | 再导出 | ⚠️ 同上 |

**关键事实（决定了它是否"其实已经不用了"）**：
原生路线传 `rsimem_semantic_writeback_mode = "disabled"`
（`experiments/adamem/adamem_launcher.py:192`），而该参数在
`benchmarks/past-bench/src/past_bench/runner/self_evolve.py:150` 只允许
`{"disabled", "static"}`，并在 `:158`/`:173` 用 `!= "disabled"` 守住 flat 写入路径。

⇒ **flat 写入路径在我们的实验里不被执行**，但这些模块**仍在模块级被 import**，
所以**不能靠"没人调用"来判断可删**。

---

## 2. ⛔ 绝对不能删的两样东西

| 对象 | 原因 |
| --- | --- |
| `outputs/adamem_full_suite_20260908/formal_manifest.json` | **它是 L3 原生 manifest 的构建源**。`build_formal_manifest` 硬性要求 schema `rsimem-adamem-full-suite-formal-manifest-v1`，26 个 family 的权威名单、`cutover_label` 与 fixture digest 全在这里。删了 L3 无法重建 manifest。 |
| `outputs/adamem_mem0_full_trajectory_26family_20260912/` | **§3.7 全部离线实证的证据基础**：78 个配对 replicate、58 次真实更新、M1 零误杀、声明面闸门 −0.0171、16% 有害率、签名分组样本量。论文直接引用。 |

⚠️ **`AdaMemCondition.MEM0_STATIC` 的枚举名很坑**：它在**原生**路线里被当作
`HermesNative_static` 使用（`hermes_native_formal_launcher.py:55`）。
但**产物里的 `condition` 字段是正确的 `HermesNative_static`**（通过 `condition_label` 传入），
所以只影响代码可读性。**改枚举值会破坏历史 artifact 兼容与 digest 口径 → 只加注释，不改值。**

---

## 3. 分层架构（用户提案，收紧后）

```text
L3  我们的方法（RSIMem）   验收校准 + 证据契约 + fail-closed 信息闭合
      ↓ 决定"RSI 这次的候选更新该不该保留"
L2  RSI 方法              AdaMem / EvolveMem / MemEvolve —— 从反馈产生候选更新
      ↓ 产生 patch / config delta / provider 源码
L1  记忆基底              Hermes native memory（被更新的对象）
      ↓
L0  agent + 任务
```

**⭐ 必须现在拍板的设计风险**：L3 在 L2 之上，**L2 自带的门怎么办**？

| 接法 | 含义 | 评价 |
| --- | --- | --- |
| **(A) 替换** | 拿掉 RSI 自带的门，换成我们的门 | ✅ **头条实验用这个**：同方法、只换门，最干净的因果证据 |
| **(B) 嵌套** | 我们的门包在它们的门外面 | ⚠️ **混淆**：结果变了不知是哪个门；两层串联双重收紧，可能把收益全砍掉（**就是 −0.0171 那个错误的结构**） |

已有的自带门（全部 `[V]`）：EvolveMem `acceptance_threshold=0.003`；MemEvolve 无阈值配对
选择门 + 固定判据冒烟门；Recuris 固定 bootstrap + `reg_cap`；AdaMem / MemQ **无门**。

**副产品**：四层结构让"最终指标变化是 L3 还是 L2 的功劳"成为必须回答的问题 →
**强化了 `CampaignLedger` 的必要性**（须记录每次候选更新的来源层）。

**为什么不需要第二个基底**：我们的主张是关于**反馈通道与验收决策**的，与记忆基底无关。
唯一会需要第二基底的主张是"反馈通道的作用不依赖记忆基底"——**这条我们不需要，放弃**。

---

## 4. 执行阶段

### 阶段 0 — 现在做（零风险，纯文档）
- [ ] `mem0_flat/__init__.py` 顶部加注释：命名遗留、与 Mem0 产品无关、原生路线依赖 `adamem_adapter`
- [ ] `implementation_handoff_checklist.md` 记一条技术债
- [ ] L1 基底锁定为 Hermes native memory，写进 `paper_positioning.md` 分层图

### 阶段 1 — 现在做（只动实验侧，零风险）
- [ ] 确认 `experiments/adamem/adamem_validation_{manifest,launcher,aggregate,audit,smoke,preflight}.py`
      是否还有活引用
- [ ] 若只被测试引用 → **连同测试一起归档到 `docs/archive/`，不硬删**（保留 provenance）
- [ ] **保留** §2 的两个 outputs 目录

### 阶段 2 — deadline 后（协调重构，含主线区域）
- [ ] 把 `mem0_flat/adamem_adapter.py` 中路线无关的部分
      （`AdaMemPolicy` / `AdaMemFeedbackView` / `update_policy` / `AdaMemUpdateResult`）
      提到 `semantic/adamem/`，使原生路线不再依赖 `mem0_flat` 这个名字
- [ ] 再评估 `mem0_flat/{policy,prompts,prompt_adapter,utility_gate}.py` 能否整体退役
      （需同时改 `src/rsimem/memory/*` 6 个文件 + `hosts/hermes/hermes_past_bridge.py`）
- [ ] 验收：全量 pytest 基线 + `hermes_adamem_preflight` + L3 materialization 重跑

### ⛔ 永不做
改 `AdaMemCondition.MEM0_STATIC` 的枚举值。

---

## 5. 复现本文件结论的命令

```bash
# 1) 没有真正的 Mem0 依赖
grep -rn "^import mem0\|^from mem0" --include=*.py src/ experiments/ tests/

# 2) mem0_flat 的引用方
grep -rn "mem0_flat" --include=*.py src/ experiments/ tests/ | grep -v __pycache__

# 3) 原生路线禁用 flat 写入
grep -n "semantic-writeback-mode" experiments/adamem/adamem_launcher.py
grep -n "disabled" benchmarks/past-bench/src/past_bench/runner/self_evolve.py | head

# 4) L3 manifest 构建源
grep -n "DEFAULT_SOURCE_FORMAL_MANIFEST" experiments/adamem/hermes_native_formal_cli.py
```
