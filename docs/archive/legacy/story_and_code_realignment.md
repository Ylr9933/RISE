# 故事逻辑与代码对齐（Story & Code Realignment）v2

Status: `current; v2 按用户 2026-09-16 的两次纠偏重写`
Date: `2026-09-16`

> **v1 的问题**：我把一堆"他们这里有问题"的观察捡起来，把故事转成了**批判型**
> （"领域把重复自我改进叫做 RSI，我们指出这个混淆"）。**那是错的。**
> **本 v2 改回建设性的信息论故事。批判降级为"动机"。**

---

## 0. 一句话故事

> **从信息论的角度：一个记忆系统要能递归地自我改进，至少需要看到什么信息？**

不是"领域错了"，而是"**这个问题现在没有答案，而它需要一个工具才能回答**"。

---

## 1. 为什么这个问题现在没答案

| 事实 | 后果 |
| --- | --- |
| 每个方法**隐含地**固定了自己能看到的通道，**从不消融**（调研 8 个方法，0 个做过"固定方法、只换输入"的消融） | 领域报告收益，但**说不出收益来自哪条信息** |
| 异构方法各带一套输入 | **无法在同一个信息边界上比较** |

**⇒ 这两条是动机，不是论点。** 论文不写"他们错了"，写"**我们要回答这个问题，先得造出能控制信息的工具**"。

---

## 2. 设计的原语：**通道清单**（不是阶梯）

> 用户 2026-09-16：*"我们也不一定是做阶梯状的，我觉得其实就并行选，而不是一定要阶梯状，不一定要定死。"*

**通道清单**（每个可独立开/关）：

```text
terminal_outcome        终局结果
trajectory              轨迹
canonical_events        规范化过程事件（记忆系统自己做了什么）
provenance_joins        记忆之间的派生关系
counterfactual_replay   反事实重放
update_process_memory   更新过程记忆（L 轴，见 §5）
resource_telemetry      资源遥测
```

**⚠️ 不是嵌套阶梯。** 任意子集都合法；`F0–F5` 只是几个**命名便利**（约定），不是约束。

**为什么不用嵌套阶梯**：
1. **嵌套强制冗余**：要测 MemQ 的 provenance，按阶梯就必须**同时**给它 outcome + trajectory + canonical_events——但那可能不是它需要的
2. **嵌套混淆归因**：如果 A 比 B 多三档，你**无法说清是哪一档**起了作用
3. **基准自己也这么做**：它的消融脚本是 **add-one**（`run_hermes_plus_mechanisms_full.sh`）与 **leave-one-out**（`..._full_minus_one.sh`），**不是爬梯子**

**消融方式**：**add-one**（从空集合逐个加）+ **leave-one-out**（从满集合逐个去）。

> **代码影响**：`src/rsimem/benchmarks/past/adapter_contracts.py` 的 `_FEEDBACK_ALLOWLIST`
> 现在是 6 个固定命名集。需放宽为**允许显式任意子集**，`F0–F5` 降为命名便利。

---

## 3. 用途一：**让三个异构 baseline 能跑起来**

> 用户 2026-09-16：*"我们这里阶梯消融其实也是为了能够先跑起来那三个 baseline……设置的。"*

| 方法 | 它**必须**拿到的通道 | 依据 |
| --- | --- | --- |
| **AdaMem** | `trajectory`（+ `terminal_outcome`） | 它的更新器读 prefix 的轨迹；outcome 让它有反馈 |
| **MemQ** | **`provenance_joins`** + `terminal_outcome` | 缺 provenance 时 `compute_bellman_td_and_accumulate` **静默产零边**，退化成单步 EMA `[V]` |
| **Recuris** | **`update_process_memory`(L1)** + 轨迹 + 失败细节 | 它的 `gates.py` 第 4 道门就是 `Ledger`；诊断器读 `matrix` + `trajectories` + `failure_details` `[V]` |

**⇒ 通道清单首先是集成契约**：没有"声明所需通道 + 缺料 fail-closed"，三个方法各带一套输入，**不可比**。

**实现**（已设计，见 `layer2_architecture.md` §3）：

```python
@dataclass(frozen=True, slots=True)
class InformationRequirement:
    required_channels: frozenset[str]        # ← 任意子集（这就是"并行选"）

def audit_information_closure(*, requirement, supplied_channels) -> None:
    missing = requirement.required_channels - supplied_channels
    if missing:
        raise InformationStarvation(...)     # fail-closed，绝不静默降级
```

**⇒ 这把"方法能在我们框架下跑"从一句口号变成一个**可校验的断言**。**

---

## 4. 用途二：**必要性实验**

| 性质 | 实验形式 | 判据 |
| --- | --- | --- |
| **必要** | **leave-one-out** | 去掉它 → 改进显著变差 |
| **充分** | **add-one** | 加上它 → 达到满配效果 |
| **非单调** | 两者都做 | 某些通道加上去**没用甚至有害**（已知旁证：MemQ 把过程事件当奖励是**显式 no-op**） |

**不预设阶梯，只设"通道 × 开/关"，让数据说话。**

---

## 5. L 轴：递归的判据（正交于任务证据）

> 用户 2026-09-16：*"不然我们这里不能叫做 RSI 了，只能说是重复多次的 self-improve。"*

```
L0   更新过程记忆：无          → 算子每轮失忆 ⇒ 重复的 self-improve
L1   更新过程记忆：有历次 (改动, 结果, 决策)   ⇒ 递归链闭合
```

**这是信息论命题，不是批判命题**：没有关于**自己更新历史**的信息，算子拿不到反馈，
**递归链断掉**，退化成重复应用。

**依据 `[V]`**：Recuris 是 L1（`gates.py` 的 `Ledger` = "the do-not-repeat record"）。
**PAST-Bench 不适用 L**（它的 agent 从不改自己）。

**⇒ "L 是否必要"是一个可以直接测的问题**（见 §6 D2）。

---

## 6. 数据与评估

### D1 — PAST-Bench（26 family / 204 episode），**完全用它的原生评估**

```bash
past-bench evolve --family <ability>/<family> --agent hermes \
    --runtime local --sandbox --sandbox-tools \
    --compare-no-persistence --judge-model <judge> --trace-dir <dir>
past-bench v2-report <dir>          # 需要 sequence_comparison.json
```

→ `v2_task/family/ability/benchmark_report.json`

| 指标（`metrics/v2_layer1.py`） | 定义 |
| --- | --- |
| `BaselineHeadroom` | `1 − baseline avg` |
| `OutcomeDelta` | `eval − baseline` |
| **`AblationLift`** | `(eval−base)_on − (eval−base)_off` ← **配对的价值** |
| `AutonomousReuseRate` / `TransferRobustness` / `ShortcutResistance` / `MechanismConfidence` | 见源码 |
| **`FamilyEvolveScore`** | `max(0,AblationLift) × MechanismConfidence × AutonomousReuseRate × TransferRobustness` |

**分组必须用基准的四个 ability**（`memory_ability` / `procedural_ability` /
`proactive_information_gathering` / `update_ability`），唯一正确来源是 `v2_ability_report.json`。

**零成本的官方对照**：`--reflection-off`（`cli.py:3703`）= 基准自带的反馈通道消融。

**三个必须写进论文的基准怪癖**：①PG01–06 被静默排除在头号指标外（头号数只覆盖 20/26 族）；
②shipped config 与 `family.yaml` 不一致（204 vs 可重生成的 215）；③`reflection` 的两种含义
（遥测反思不打分 vs manifest 声明的 reflection 任务正常打分）。

### D2 — τ²-Bench（retail / airline，经 Recuris 的 setup），**L 轴的测量场所**

- 唯一有**真多轮协议**的数据集（`rounds: 4`，`k: 4`，`max_sims: 1400`）
- 自带 **train / dev / test** 三段纪律（test 从不枚举）+ 回归哨兵
- 评估：`avg@4` + **paired task-clustered bootstrap 95% CI**
- 可行性已实测：GitHub 通、依赖极简、**不需 Docker**、模型可配、有 `ScriptedLLM` 可离线

**L 的必要性实验**：Recuris 每轮注入 `review + lessons + ledger tail + changelog + regression suspects`
→ **关掉这些注入 = L0，打开 = L1** ⇒ 直接问"递归信息是否必要"。

⚠️ **三条风险**：①要拉 tau2-Bench + 打 **901 行 patch**；②LLM 成本不小（可调）；
③是别人的 30k 行代码。

---

## 7. 论文骨架（信息论版）

1. **问题**：递归自我改进需要什么信息？——现在没人能回答（0/8 做过输入消融）
2. **工具**：**通道清单 + 方法所需的通道声明 + fail-closed 信息闭合**（= 让异构方法可比的契约）
3. **必要性实验（D1）**：add-one / leave-one-out，测哪条通道必要、充分、非单调
4. **递归的判据（D2）**：L0 vs L1 —— 去掉更新历史，"递归"还成立吗
5. **代价维度**：信息不是免费的（`resource_telemetry`；领域目前不计这笔账）

---

## 8. 代码盘点（判据：**它是仪器 / 基准 / 被测方法吗？三者都不是才删**）

| 类别 | 例子 | 处置 |
| --- | --- | --- |
| **① 仪器** | F 阶梯/通道定义（`benchmarks/past/adapter_contracts.py`）、**`native+ledger` 台账与桥**、信息闭合审计、`AcceptanceRule` | ✅ **留——这是贡献本身** |
| **② 基准自己的** | PAST-Bench 本体、`v2-report`、四个 ability、原生遥测 | ✅ 留 + **改用** |
| **③ 被测的方法** | `mem0_flat/adamem_adapter.py`（AdaMem 策略）、`hermes_adamem_policy.py` | ✅ 留 |
| **④ 我们发明的、与通道无关的** | **`Semantic/Episodic/Procedural/Proactive` 分类**（`all_memory_off_formal_aggregate.py:21-26` + 副本）、按旧分类聚合的主表脚本、mem0 路线的 6 个实验模块 | 🗑️ **删 / 重写** |
| **⑤ 冗余实现** | mem0-flat 的记忆实现（`policy` / `prompts` / `utility_gate`） | 🗑️ 退役（需协调重构） |

### 8.1 `native+ledger` **是仪器，不是候选删除项**

我 v1 把它写成"取舍"，那是在错的框架下想的。它提供的正是通道：

| 它产出 | 供给哪条通道 |
| --- | --- |
| `rsimem_memory_events.jsonl` | `canonical_events` |
| 操作图 / 派生关系 | `provenance_joins` |
| 策略决策台账 | `update_process_memory`(L1) 的原料 |

**⇒ 删了它，通道就无法控制——而"控制信息"是我们唯一要做的事。**
（`rsimem_mode` 三个取值：`native` / `native+ledger` / `native+adapter+ledger`；
`native` 时桥不激活。）

### 8.2 必须验证的前提：**插桩是纯观测**

`native` vs `native+ledger` 跑同一个族，分数应**相同**。
不同 ⇒ ⚠️ 插桩扰动了行为（我们所有"观测不扰动"的主张都会塌）。**这条对照必须做。**

---

## 9. 未决

1. **D2（τ²-Bench）做不做** —— 它是 L 轴唯一的测量场所
2. **W6 轮次循环做不做** —— 若 D2 做，W6 不必要（τ² 已有真多轮）
3. **`_FEEDBACK_ALLOWLIST` 放宽为任意子集** —— 决定三个 baseline 能否按各自所需通道跑
4. **连续分数能否进通道**（`_FORBIDDEN_KEYS` 禁 `task_score`，当前只给 `passed`）
5. **旧主表两行（`Mem0Static` / `Mem0+AdaMem`）撤不撤**
6. **`native` vs `native+ledger` 的插桩对照**（§8.2）


---

## M 轴：元层开放性（与 L 轴正交，2026-09-16 定名）

**问题**：改进者本身在不在被搜索的空间里？改哪里、怎么改、什么算改好了、为什么这算好——
这四件事是谁定的？

| 元层要素 | 含义 |
| --- | --- |
| **位点** | 改哪里（哪个组件 / 参数 / 产物） |
| **算子** | 怎么改（patch 形状、搜索方式） |
| **验收** | 什么算改好了（门槛 / 判据） |
| **目标** | 为什么这算好 |

- `M0` **元层冻结**：四要素全由设计者写死，方法只在给定空间内**选点**。
- `M1` **位点自选**：系统能定义新位点（槽位集合本身可写）。
- `M2` **完全自指**：连验收判据与目标也可被改写（Gödel machine 那一类）。

### 先定作用域：self 指的是**记忆系统**（2026-09-16 用户定调）

**RSI 永远是相对某个边界说的**——「自我改进」必须先回答「**自我**指什么」。我们的作用域是：

> **self = memory system。** 我们做的是 **memory-system RSI**：
> 用记忆系统自己的历史，去改进记忆系统本身。

在这个作用域里，**「封闭空间」是合法的声明，不是缺陷**：

- 外层的 agent、基座模型、任务，以及我们这些作者，都在**声明边界之外**——任何 RSI 定义都不
  要求把这些也放进搜索空间（否则没有任何实例能成立）；
- 所以只要一个方法**能改自己的记忆规格、并且用自己的历史来改**，它在这个作用域里
  **就是 RSI**。Recuris 尤其如此：它声明的 self 就是记忆系统本身
  （Skill Memory `M = (E, W, ρ, C)`；`README:38` "evolving its memory instead of its weights
  or its prompt"）——**与我们的作用域完全一致**。

**⇒ 论文口径**：我们说「我们研究 **memory-system RSI** 需要什么信息」，既准确，也不需要对
别人是否算 RSI 下判断。M 轴随之**以该作用域为基准重新校准**（不是以整个 agent 为基准）。

### 判据（最终版）：元层四要素是不是**可写状态**

先纠正一个容易说错的说法：**判据不是"它还在用 enum"**。enum 只是症状。真正的判据是
**可写性**：

> 定义改进算子的那四样东西（位点 `L`、算子 `P`、验收 `A`、目标 `O`），
> **是不是系统自己可以改写的状态？**
> - 四者都不可写 ⇒ 系统能改 `S`，但改不了"决定 `S` 怎么改"的东西 ⇒ **M0**
> - `L` 或 `P` 可写 ⇒ 系统能造出新位点/新算子 ⇒ **M1**
> - `A`、`O` 也可写 ⇒ 连"什么算改进"都能改 ⇒ **M2**

两点补充，避免把判据说偏：

1. **enum 不是判据，可写性才是。** 一个**系统能编辑**的 enum 已经算 M1；反过来，一个
   完全自由形式的 patch 空间，只要验收规则与目标由设计者冻结，仍然是 M0。
   Recuris 判 M0 的理由是**不可写**（`carrier`/`primitive` 是 enum、patch schema 固定、
   门槛与 `reg_cap` 是 config），enum 是这个不可写性的**可见症状**。
2. **`A` 与 `O` 是承重的那一半。** 即使某系统能发明新位点，只要"什么算改好了"仍由设计者的
   门决定，改进方向就仍由设计者拥有。**封闭元层意味着一块天花板**：系统最多走到别人划定的
   空间里最好的那个点。

（严格文献里 Gödel machine 还多一条：改写被采纳前要**能证明**它更好。那是 `A` 自指之上的
额外认识论义务，属于设计选择，不是"是不是 RSI"的定义要求。）

### 两轴合起来的 2×2

| | **M0 元层冻结** | **M1+ 元层开放** |
| --- | --- | --- |
| **L0** 看不到自己的更新史 | 重复的 self-improve（PAST-Bench 的 agent 只累积经验、从不改自己） | 无记忆地乱改自己 |
| **L1** 看得到自己的更新史 | **★ 现有一切可跑的方法**（AdaMem / MemQ / Recuris / EvolveMem） | **真正的 RSI（目前为空）** |

**论文用途**：这张表定位我们的工作——可跑的方法全在左下格，右上一格为空。
**注意口径**：左下格**仍然可以叫 RSI**（改动自己的规格、并用自己的历史来改，这是货真价实的自我改进），准确的说法是「**元层封闭的 RSI**」；与理想 RSI 的差别只在于**改进空间由谁划定**。我们不去断言别人标错了标签。
"要递归地自我改进至少需要看到什么信息"这个问题必须先在这一格里问清楚。

### 附：名册逐条过表（代码依据；**不作为论文重点**）

| 方法 | L | M | 依据 |
| --- | --- | --- | --- |
| AdaMem | L0 | M0 | 位点钉死为 `semantic × extraction` 单槽位（`component_policy.py` capability）；**无验收门**（提了就改） |
| MemQ | L0 | M0 | 位点为 provenance DAG 上的 Q 值；固定 γ 的 Bellman 更新；**ΔQ 无条件 flush**（门槛是 config 常量） |
| Recuris | **L1** | M0 | L1：`driver.state_md()` 注入跨轮记忆（lessons / changelog / 跨轮丢失格 / regression suspects / latest review / ledger tail）。M0：改进位点是**设计者枚举的 `carrier × primitive` 空间**（`gates.Ledger.key = (cluster_id, carrier, primitive)`，二者为 enum），patch schema 固定，验收固定（`held_out_paired_gate` + `reg_cap`） |
| EvolveMem | L1 | M0 | 固定 δ=0.003 的验收门；42 字段 θ 的取值空间由设计者界定 |

### 作用域内的边界：连「改进机制」本身也由设计者写死

把 M 轴按上面的作用域重新校准后，这条不再是缺陷，而是**这个类别目前的边界**：
**在 memory-system 作用域内，连「改记忆系统」的那套机制本身也由设计者写死**——
位点集、patch schema、验收门槛都不是记忆系统可以改写的状态。Recuris 亦然
（`carrier × primitive` 是 enum、schema 固定、`reg_cap` 是 config）。

RSIMem 的六个组件因此不是「够不到 M1 的失败」，而是**与声明作用域一致的设计选择**：
六个组件就是「设计者可以钉住的记忆位点清单」。六个组件（extraction / persistence / organization /
retrieval / exposure / use）就是一份"设计者可以钉住的位点清单"，方法通过**声明**自己作用于
哪个 component 来接入 ⇒ 本框架在定义上只承载 **M0** 这一类方法，**"再多接几个方法"永远
到不了右上一格**。要够到 M1，槽位集合本身必须可写，而这会把验收权交给方法自己——正好撞上
硬不变量「RSIMem 只做输入侧收窄，不干预方法的输出决策」。

### "recursive" 一词的两种用法（消歧，不是纠错）

- **(a) 迭代递归 / 循环**：同一个算子反复施加，每轮输出喂给下一轮。
- **(b) 自指递归**：算子改写算子。

PAST-Bench 与 Recuris 标题里的 "recursive" 都是 **(a)**；而 "recursive self-improvement"
这个标签的言外之意是 **(b)**。L 轴与 M 轴正是用来把这个歧义拆开的：
**L 管"算子能不能记住自己"，M 管"算子能不能重写自己"。**
