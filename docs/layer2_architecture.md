# 层 2 架构规格（Layer-2 Architecture Spec）

Status: `design; 回答"两层结构给不给得够信息"，并定下层 2 的契约`
Date: `2026-09-15`
依据：`docs/lifecycle_design_v2.md`、`docs/paper_positioning.md`、三篇方法全文精读
（MemQ / MemPro / EvolveMem）、**MemEvolve 源码实读**（`/mnt/20t/xubuqiang/MemEvolve/Flash-Searcher-main/`）。

证据等级沿用：`[V]` 源码直读 / `[A]` 摘要级 / `[S]` 二手。

---

## 0. 结论先行

1. **层 2 不是我们发明的。** MemEvolve 的 `auto_evolver` 就是一个层 2 方法
   （它演化的是**记忆系统本身**，不是记忆内容）`[V]`。所以层 2 的新颖性**不能**写成
   "campaign 级演化"，只能写成**证据契约 + 校准**。
2. **层 2 是方法名册逼出来的**：三个缺口各自被独立方法要求（见 `paper_positioning.md` §5.2）。
3. **本轮新增一个关键架构事实**：`EvolveLab.take_in_memory(TrajectoryData)` 是**我们
   F 阶梯的天然插入点**，且它后面有 **14 个记忆更新器** `[V]` → 跨算子反馈消融的成本从
   "每个方法数周"降到"一个适配器"（§7）。

---

## 1. 层 2 的职责边界

```text
层 2 · campaign lifecycle（跨轮；**改的是记忆系统规格**）
  ├─ 收集每次 update 尝试的结构化情节（CampaignLedger）
  ├─ 从证据里算"这次该不该接受"（AcceptanceDecision）
  ├─ 校验信息闭合（required ⊆ supplied），缺就 fail-closed
  └─ 决定还要不要继续尝试（更新日程由**方法**决定，见 §6）

层 1 · runtime lifecycle（任务内；**改的是记忆内容**）
  └─ 六组件：extraction / persistence / organization / retrieval / exposure / use
```

**层 2 不做的事**（否则又变成干预输出）：
- 不决定方法"要不要更新"（§3 的不变量）；
- 不替方法设更新轮数（§6）；
- 不把 benchmark 的声明元数据当准入条件。

---

## 2. 三个一等契约

层 2 需要三样东西，**每一件都被 ≥1 个独立方法要求**（`[V]`）：

### 2.1 `CampaignLedger` —— 更新过程记忆（缺口 D）

来源 `[V]`：Recuris 每轮把 review / lessons / ledger tail / changelog / regression
suspects 写文件并重注入，`blocked_keys` 封禁已试失败的 patch；
**EvolveMem 也独立做了同一件事**——最近 12 次 `ACCEPTED/REJECTED` 尝试史回灌进诊断提示
（`evolution.py:566-577, 613`）`[V]`。

```python
@dataclass(frozen=True, slots=True)
class UpdateAttempt:
    attempt_key: tuple[str, str, str]   # (component, action, target) —— 可封禁
    signature: FailureSignature         # §5 的签名，用于校准
    parent_policy_version: str
    candidate_policy_version: str | None
    decision: Literal["accepted", "rejected", "abstained"]
    decision_evidence: Mapping[str, float]   # 门用到的量（见 §4）
    observed_delta: float | None        # 事后回填，用于校准历史
    cost: ResourceSample                # §2.3
    run_id: str;  episode_id: str;  evidence_plane: str
```

⚠️ **边界**：`lessons`（自然语言经验）可能携带任务内容 → 必须声明 evidence plane
并过与 `_FORBIDDEN_KEYS` 一致的扫描（`lifecycle_design_v2.md` §3.4 未决项 2）。

### 2.2 `MemoryCreationProvenance` —— 跨阶段 lineage 边（缺口 B）

来源 `[V]`：MemQ 的 Q 值反向传播依赖"新记忆创建时检索到了哪些记忆"的父子边；
**没有这条边，MemQ 的 `compute_bellman_td_and_accumulate` 静默产出零边**
（`memq/service/memory_service.py:697-803`）。

```python
@dataclass(frozen=True, slots=True)
class MemoryCreationProvenance:
    created_artifact_id: str
    visible_artifact_ids: tuple[str, ...]   # 创建时被检索/注入的集合
    observed_at_event: str
    run_id: str;  episode_id: str;  task_id: str
    evidence_plane: str
    edge_digest: str
```

产出点：`semantic_loop` / `live_writeback` 在 ADD 时从 stage 4 检索证据取
`visible_artifact_ids`。**必须持久化，不淘汰**（MemQ 用 FIFO 上限 10000；我们要完整）。

### 2.3 `ResourceSample` —— 资源遥测（缺口 C）

来源 `[V]`：**MemEvolve 的 Pareto 三目标确认为 `(accuracy, total_tokens, execution_time)`**
（论文 §4.2 p.7 原文 `F_j ≜ (Perf_j, −Cost_j, −Delay_j)`；代码
`MemEvolve/core/auto_evolver.py:623-761` 的 `_pareto_select_top`，注释原文
"Secondary objectives: Computational cost (total_tokens...), execution time (elapsed_time...)"）`[V]`。

⚠️ **但必须带三条限定**（2026-09-15 核实）：
1. `--use-pareto-selection` **默认 False**（`evolve_cli.py:676`），默认路径只用
   **2 个目标**（accuracy, tokens）**且丢掉时延**；默认路径是 "accuracy+token sorting"。
2. **"token budget" 不存在**——全代码 `grep -rni budget` **0 命中**。tokens 是**被最小化的
   目标 + 被记录的指标，从来不是上限**。论文里唯一的 "budget" 是幸存者预算 K=1（架构数量）。
3. 代码**确实记并用了成本**（`eval_utils.py:56 TokenCounter`、`:32 TaskTimer`，进选择），
   但**演化过程本身的开销 NOT FOUND**（`grep overhead|evolution cost|search cost` 零命中）。

```python
@dataclass(frozen=True, slots=True)
class ResourceSample:
    input_tokens: int;  output_tokens: int;  cache_read_tokens: int | None
    reasoning_tokens: int | None
    model_request_count: int;  retry_count: int;  tool_call_count: int
    wall_time_ms: int;  step_count: int
```

⚠️ 与 `usage_accounting` 的关系：**已有一半**（RSIMem 已记 `model_call_usage` / `model_usage`）。
v2 要做的是**从"账本"升格为"可供 updater 消费的反馈通道"**，并声明它属于哪个 evidence plane。

**⚠️ 并且它现在是头条实验的前置条件**：跨方法对比若固定方法内部轮数就不公平、放开轮数就
不可比，**只有把成本如实记账才能对齐**（`paper_positioning.md` §5.4）。

---

## 3. 新原则：信息闭合必须可执行且 fail-closed

**这是 F 阶梯的对偶。** 定义：

```python
@dataclass(frozen=True, slots=True)
class InformationRequirement:
    """方法声明的输入需求。"""
    feedback_level: str                                  # "F0".."F5"
    required_channels: frozenset[str]                    # 超出 F 阶梯的通道（层 2 契约）
```

```python
def audit_information_closure(
    *, requirement: InformationRequirement, supplied_channels: frozenset[str],
) -> None:
    """缺料即 fail-closed。绝不静默降级。"""
    missing = requirement.required_channels - supplied_channels
    if missing:
        raise InformationStarvation(
            f"method requires {sorted(missing)} but the harness supplied "
            f"{sorted(supplied_channels)}"
        )
```

**依据 `[V]`**：MemQ 缺 F4 时**不报错**——退化成 γ=0 单步 EMA，而结果看起来仍然"跑过了"。
**没有这条，跨方法"同一边界对比"不成立。**

**对每次 run 记录**：`supplied_channels`（新增字段，与 `request_digest` 并列，**不改变
`request_digest` 本身**——主实验输入不变性约束）。

---

## 4. 验收决策接口

把"接不接受一次自我修改"做成可替换的接口。**注意：本节是候选方法空间，不是已锁定的贡献**——
M2 已在冻结数据上被证伪（见 `l3_thesis_options.md` §0），因此 L3 的最终形态仍开放。

```python
class AcceptanceRule(Protocol):
    def decide(self, *, evidence: UpdateEvidence) -> AcceptanceDecision: ...
```

三个实现，按当前证据强度排序：

| 实现 | 规则 | 证据 |
| --- | --- | --- |
| `NoGate` | 一律接受（**AdaMem / MemQ 的现状** `[V]`） | 基线对照 |
| `FixedThreshold` | `delta > δ`（**EvolveMem 的现状，δ=0.003**；Recuris 的固定 bootstrap+`reg_cap`）`[V]` | 领域现状对照 |
| **`M1 NoHeadroom`** | 基线已满分 → 弃权 | ✅ **零误杀，数学必然**（§3.7 结论 1） |
| **`M2 CalibratedLCB`** | `mean(Δ｜signature) − k·sd(Δ｜signature)/√n > 0` | ⛔ **已被自己的回放证伪**（误杀 13 有益、均值 +0.0011）→ 保留为**已实现的反例**，不再是候选规则 |

⚠️ **M2 的修正必须记住**（`lifecycle_design_v2.md` §3.6.1）：**门槛不能设在方差上。**
`skill` 签名方差最大（sd 0.118）**但其均值也最大**（+0.0463），"高方差→提高门槛"会砍掉
唯一真正赚钱的组——**这是 −0.0171 那个错误换个变量重犯**。正确形式是**下置信界**。

---

## 5. campaign 的单位与签名粒度（**样本量是硬约束**）

**签名定义不是自由的——它受样本量约束。** 实测（冻结数据，58 次真实更新 = 全部样本）：

| 签名定义 | 组数 | 最大组 | 中位 | ≥10 样本的组 |
| --- | ---: | ---: | ---: | ---: |
| 声明面 | 5 | 24 | 9.0 | 2 |
| 声明面 × B0 桶 | 11 | 9 | 6.0 | **0** |
| family | 26 | 3 | 3.0 | **0** |

**设计结论**：
- **campaign 必须跨 family 池化**，不能按 family 建 → 这就**定义了层 2 是 campaign 层
  而非 per-family 层**（现在有了定量理由，而不只是概念选择）。
- 签名粒度要**粗到每组 n ≳ 10**；更细的签名只能用层叠收缩（hierarchical shrinkage）
  借用其它签名的信息。
- **样本量是实验设计需求**：要校准就得产出足够多的更新次数。

---

## 6. 更新日程是**方法**的输出决策（新不变量的第二个推论）

§3 的不变量是"输入侧收窄，输出侧不干预"。推论：

> **`update_budget = 1` 是 AdaMem 自己的协议形状，不是框架不变量。** 框架固定它就是
> 用另一种方式替方法决定输出——**与刚删掉的 `not_applicable` 闸门同类**。

证据 `[V]`：Recuris 是 **4 轮 × 1400 次模拟**；EvolveMem 默认 **7 轮**（`P:16`）；
MemEvolve 是**多代演化**。把任何一个压成 1 轮都是改掉它的方法。

**解法：固定测量协议，放开方法日程。**

| 固定 | 自由 |
| --- | --- |
| prefix → N 轮 → matched suffix 的**测量**结构；总评测 suffix 相同；fixture/模型/family 相同 | 方法内部轮数、停止准则、是否弃权 |

→ 由此**缺口 C（资源遥测）成为前置条件**：不同轮数的成本必须如实记账才能对齐比较。

---

## 7. ⭐ 新架构事实：F 阶梯的天然插入点（**大幅降低成本**）

**EvolveLab（MemEvolve 随仓库发布的统一记忆代码库）提供了一条极干净的公共接口** `[V]`：

```python
class BaseMemoryProvider(ABC):                       # EvolveLab/base_memory.py:10
    def provide_memory(self, request: MemoryRequest) -> MemoryResponse
    def take_in_memory(self, trajectory_data: TrajectoryData) -> tuple[bool, str]
    def initialize(self) -> bool
```

```python
@dataclass
class TrajectoryData:                    # EvolveLab/memory_types.py:102
    query: str
    trajectory: List[Dict[str, Any]]     # ← 轨迹
    result: Optional[Any] = None         # ← 终局 outcome
    metadata: Optional[Dict] = None      # ← 可放过程事件 / 资源
```

**这是决定性的**：`take_in_memory` 是所有 provider 的**唯一写入漏斗**，而
`TrajectoryData` 的字段**恰好对应我们 F 阶梯的档位**：

| 我们供给 `TrajectoryData` 的内容 | 对应档位 |
| --- | --- |
| 只填 `result` | **F1**（终局 outcome） |
| 再填 `trajectory`（messages/tool_calls/visible_output） | **F2** |
| 再往 `trajectory`/`metadata` 里放规范化过程事件 | **F3** |

**⇒ 一个适配器 = 受控反馈档下的 14 个记忆更新器。**

`MemoryType` 枚举里已实现 14 个（`[V]`，`EvolveLab/memory_types.py:26-39`）：
AGENT_KB / SKILLWEAVER / MOBILEE / EXPEL / LIGHTWEIGHT_MEMORY / CEREBRA_FUSION_MEMORY /
VOYAGER / DILU / GENERATIVE / MEMP / DYNAMIC_CHEATSHEET / AGENT_WORKFLOW_MEMORY /
EVOLVER / MEMFACTORY，对应 provider 文件 1774–1806 行不等
（`lightweight` 1806、`cerebra_fusion` 1601、`memfactory` 976、`agent_kb` 804、
`evolver` 687、`memp` 507、`expel` 447、`mobilee` 409、`skillweaver` 389、
`dynamic_cheatsheet` 364、`voyager` 349、`generative` 321、`agent_workflow_memory` 318、
`dilu` 296），**LOC 量级说明是真实现而非桩**（子代理正在逐文件核实）。

⚠️ **诚实限定**：这 14 个是**记忆架构**（检索/摄入策略），**不是** RSI 自进化方法。
它们适合支撑"**反馈通道对多种记忆更新算子是否重要**"这一主张，
**不能**替代"RSI 方法"名册。引用时必须区分。

**⚠️ 定位修正**：MemEvolve 的 `auto_evolver` **本身就是层 2 方法**（演化记忆系统规格，
用 `(accuracy, tokens, time)` Pareto 选优，**默认关闭**）`[V]`。所以：
- 层 2 的卖点**不能**是"campaign 级演化"（他们有了）；
- 只能是**证据契约 + 校准 + fail-closed 闭合**。

**⚠️ 同时修正两条我们自己的错误陈述**（MemEvolve 精读核实）：
- "MemEvolve tracks a token budget" → **REFUTED**，全代码 `grep budget` 零命中；
- "MemEvolve distils experience into reusable tools" → **PARTIALLY**，只有 SkillWeaver /
  演化后的 Cerebra 的记忆表示是工具；外层更新算子产出的是 **provider 的 Python 源码**。
- **它的反馈档位是 F3，不是 F4/F5**：更新器只看到 `memory_guidance` 文本 + 记忆库内容，
  没有 provenance join 暴露给它，也没有 counterfactual replay。
  但它**确实需要 harness 插桩** → 支持 §3 信息闭合原则的前提。

---

## 8. 与现有代码的映射

| 设计项 | 涉及文件 | 动作 | 归属 |
| --- | --- | --- | --- |
| §3 信息闭合声明 + 审计 | 新增 `src/rsimem/evaluation/information_closure.py` | 新建 | 审计方 |
| §3 `supplied_channels` 记录 | `experiments/adamem/adamem_launcher.py`、`benchmarks/past/adapter_contracts.py` | 加字段（**不动 `request_digest`**） | 需登记 |
| §2.1 `CampaignLedger` | 新增模块（建议 `src/rsimem/campaign/`） | 新建 | 审计方 |
| §2.2 provenance 边 | `memory/semantic_loop.py`、`memory/operation_graph.py`、`memory/live_writeback.py` | 新增契约 + 产出点 | **主线区域，须登记** |
| §2.3 `ResourceSample` | `memory/evidence_planes.py`、`evaluation/usage_accounting` | 升格为反馈通道 + 定 plane | 需登记 |
| §4 `AcceptanceRule` | 新增 `src/rsimem/campaign/acceptance.py` | 新建（M1/M2 实现） | 审计方 |
| §7 EvolveLab 适配器 | 新增 `experiments/memevolve/` | 新建 | 审计方 |

---

## 9. 未决（需要拍板）

1. **缺口 C 的 evidence plane**：`benchmark_audit` 还是 `pure_process`？
   （现有 `evidence_planes.py` 只允许 3×2 的 plane×source 组合 `[V]`。）
2. **`lessons` 的 content-safe 边界**如何做？
3. **词汇表统一**：重命名还是保留旧名做别名？（影响已冻结 artifact 可读性）
4. **签名粒度的最终选择**：粗签名（5 组，2 组够样本）还是粗签名 + 层叠收缩？
5. **是否把 EvolveLab 的 14 个 provider 纳入名册**（作为"多算子"证据，而非 RSI 方法）？
   这决定要不要新建 `experiments/memevolve/`。
