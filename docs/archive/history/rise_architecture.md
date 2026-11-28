> 历史文档，保留整理前的研究记录。文中的状态、代码路径和结果应按当时版本理解。
> 完整上下文与原始相对链接见 [整理前的版本](https://github.com/Ylr9933/RISE/blob/71310c4e68c65a21904f631b1fc31909967d03ac/docs/rise_architecture.md)。

# RISE 架构设计

> 状态：**提案**。本文档先钉边界，再写实现。
> 论文标题：`RISE: Recursive Improvement Source Evaluation`
> 副标题：`Self-Improvement or Self-Completion? Measuring What Agent Harness Evolution Actually Adds`

---

## 0. 一句话

RISE 是一个**独立的测量层**，输入是「一个 harness 自进化过程的全部产物」，输出是「这些增益里，
多少来自补全（把已有的东西搬过来）、多少来自真正的新机制」。

RISE **不是**一个方法，不提出新的 harness 进化算法，不改进任何 baseline。它提出的是**度量**。

---

## 1. 仓库决策：保留，不新建

**结论：保留 `RSIMem` 仓库，GitHub 上改名 `RISE`。**

理由不是代码复用（代码大多是 substrate 绑定的），而是**脉络即证据**：

- `docs/agent_coordination.md` R1–R35 完整记录了 memory 路线为什么走不通。**这是我们新论文
  B 节（为什么废弃旧假设）的全部论据。新仓库会把它丢掉。**
- `benchmarks/past-bench/RSIMem_MODIFICATIONS.md` 的每一条披露都是负面结果的凭据。
- 方法论资产与 substrate 无关，可以整体搬运（见 §5）。

**新建仓库是净损失**，而且会打断并行进行的 τ² 工作。

---

## 2. 命名

| 层 | 名称 |
| --- | --- |
| 论文标题 | `RISE: Recursive Improvement Source Evaluation` |
| 副标题 | `Self-Improvement or Self-Completion? Measuring What Agent Harness Evolution Actually Adds` |
| 仓库 | `RISE` |
| 新包 | `rise`（顶层包，**不是** `rsimem.rise`） |
| 旧包 | `rsimem`（冻结，见 §3） |

⚠️ **`rise` 必须是顶层包**，理由见 §4——这一条是架构保证，不是风格偏好。

⚠️ **"Self-Completion" 是本工作引入的术语**，必须在 intro 首段定义：
> *self-completion*：把 harness 本来就缺失、且人类已发表的组件补上。

不定义就会被读成既有的 "self-completion" 含义。

---

## 3. 为什么现在不重命名 `src/rsimem/`

已核实（`2026-09-25`）：

| 事实 | 数量/位置 |
| --- | --- |
| `rsimem` 字面引用 | **2,158 处** |
| `pyproject.toml` CLI entry points | **7 个**（`rsimem-ledger` 等） |
| `[tool.setuptools] packages` 显式列表 | **23 项**，且被架构测试校验与磁盘一致 |
| 另一个 agent 的未提交改动 | `experiments/tau2/knowledge_report.py` |

**重命名的收益是美学，成本是并行开发下的合并地狱。** 更重要的是：`rsimem` 里的东西
（PAST 桥接、memory system 实现、lifecycle）**新方向完全不用**，改它们没有任何收益。

**决策：`rsimem` 冻结。** 只修 bug，不加功能；不重命名；在 README 里标注为
legacy memory 实验线。τ² 侧工作零影响。

### 3.1 "冻结"的确切含义

**冻结 ≠ 删除。** `src/rsimem/`（**163 个文件 / 74,975 行**）原样留在仓库里：

| | |
| --- | --- |
| ✅ | 留在原地，不删、不搬、不改名 |
| ✅ | **现有测试保持绿色**（约 1523 个）——这是"旧路线确实被认真执行过"的凭据 |
| ✅ | 可读、可引用、可从中取用方法 |
| ❌ | 不加新功能 |
| ❌ | 不为新方向做重构 |
| ❌ | 不改名（2,158 处引用不动） |
| ⚠️ | 只修阻断性 bug |

**为什么冻结而不改名**：改名要动 163 个文件里的 2,158 处引用，而这些代码新方向
**一个字节都用不上**。更关键的是，改名有弄坏 1523 个测试的风险，**而"1523 个测试通过"
是"旧路线被认真试过"的唯一凭据**——弄坏它，文档 B 节的论据跟着变软。

新工作全部进 `src/rise/`。旧代码 = 历史存档 + 方法论资产库。

### 3.2 关于停止并行开发的说明

另一个 agent 已停用，仓库现由单一开发者控制。**这降低了重命名的合并风险，但不改变
上面的结论**——理由从"避免冲突"变为"避免弄坏已验证的资产"，而后者更硬。

---

## 4. 依赖规则（核心，用 AST 测试钉死）

三条规则，每条都可机械化检查：

### R1 — `rise` 不得 import `rsimem`

```python
# 违反即失败
import rsimem            # ✗
from rsimem.memory ...   # ✗
```

理由：`rsimem` 是**被冻结的历史**，不是依赖。一旦 `rise` 依赖它，冻结就失效了。
（反向允许：`rsimem` 可以 import `rise`，但不应发生。）

### R2 — `rise` 不得 import `rrsi`

```python
import rrsi              # ✗
from rrsi.history ...    # ✗
```

理由：**这是本工作独立性的全部依据。** RRSI 是**被测对象**。如果我们的分解逻辑 import 它的模块，
就等于用它的数据结构定义我们的度量——而这正是我们批评它的地方（`rrsi/components.py: novelty`
把"我们没搜过"当成"文献里没有"）。

**RISE 只从文件系统读 RRSI 的产物**（`runs/<domain>/` 的 edit history、git commit、
harbor job 目录、`result.json`）。产物是数据，不是 API。

### R3 — `rise` 不得 import 任何方法实现

`rise` 不 import `rsimem.memory_systems.*`、不 import 任何 baseline 的代码。
被测方法的代码与测量层**不共享进程**。

> **这三条合并起来就是一句话：RISE 只能看见文件。**
> 它读的是 JSON、git commit 和 harbor job 目录，不是任何人的 Python 对象。
> 这样"描述性 vs 因果性"的区分才站得住。

新增测试：`tests/quality/test_rise_boundaries.py`，与现有
`tests/quality/test_architecture_boundaries.py` 同风格。

---

## 5. 目标目录结构

```
RISE/
├── src/
│   ├── rsimem/                  # 冻结：legacy memory 实验线（不重命名）
│   └── rise/                    # 新增：独立分析层
│       ├── artifacts/           # 读被测系统的产物（唯一的输入面）
│       │   ├── edit_history.py  #   runs/<domain>/ 的 edit history JSONL
│       │   ├── harbor_jobs.py   #   harbor job 目录 -> 逐 trial 结果
│       │   └── harness_diff.py  #   evolve/<domain> 分支的 git commit
│       ├── moves/               # 已发表组件的可执行字典 M
│       │   ├── dictionary.py    #   装载/校验 M
│       │   └── spec.py          #   move 的 schema
│       ├── measure/             # 四个测量
│       │   ├── sparse_residual.py     # r_t
│       │   ├── heldout_move.py        # v_H*(m*)
│       │   ├── rule_locus.py          # 搜索空间 vs 搜索规则
│       │   └── completion_ceiling.py  # L
│       ├── arms/                # 受控臂
│       │   ├── literature.py    #   A
│       │   ├── bare.py          #   B
│       │   └── random.py        #   C
│       ├── probe/               # 探测任务集的构造与配对比较
│       └── report/
├── baselines/                   # 被试 harness
│   ├── README.md                #   来源与移植说明
│   └── h0_terminus2/            #   H₀；RRSI 已 vendoring 于其 third_party/
├── benchmarks/
│   ├── past-bench/              # 已 vendored（第三方）
│   ├── tau2-bench/              # 已 vendored（第三方）
│   └── terminal-bench/          # 新增：只放配置与 pin，任务不进 git
├── tests/
│   ├── core/ hosts/ benchmarks/ ...   # 现有（rsimem）
│   ├── quality/
│   │   ├── test_architecture_boundaries.py   # 现有
│   │   └── test_rise_boundaries.py           # 新增：R1/R2/R3
│   └── rise/                    # 新增：RISE 单测
├── docs/
│   ├── rise_architecture.md     # 本文档
│   ├── rrsi_reproduction_feasibility.md
│   ├── rsimem_notion_pivot.md
│   └── ...
└── tools/
    └── rrsi/                    # 补丁 + 数据集 pin + 说明（68 KB，不存代码）
        ├── patches/
        │   ├── 0001-rise-provider-and-extract-json.patch
        │   └── 0002-rise-harbor-registry-and-policy-provider.patch
        ├── tb21_registry.json
        ├── test_extract_json.py
        └── SETUP.md
```

**关键点：RRSI 不 vendoring，它留在仓库外。**

理由不是洁癖，而是**架构上本来就不需要它在仓库里**：R2 规定 `rise` 只能读 RRSI 的
**产物文件**，不能 import 它。既然耦合只有文件，RRSI 在哪都一样。**放仓库外反而更干净。**

但有一件事必须进仓库：**让 RRSI 能跑起来的那两处修改**。上游代码在我们的环境里跑不起来，
且其中一处是真实的上游 bug——没有补丁，我们产出的轨迹**任何人都无法复现**，包括我们自己。
所以 `tools/rrsi/` 只存补丁（68 KB），不存代码（1.9 MB）。

两个补丁都经过验证：干净应用到 pin 的 commit，且**逐字节**复现我们的文件（见
`THIRD_PARTY_NOTICES.md` 的哈希表）。

---

## 5.1 benchmarks / baselines / tools 的分工

仓库已有先例：`benchmarks/past-bench/` 和 `benchmarks/tau2-bench/` 都是以 **vendored 第三方
基准**的形式存放，各自带 `RSIMEM_MODIFICATIONS.md` 披露改动。

**三类东西，三套规则：**

| 位置 | 放什么 | 规则 |
| --- | --- | --- |
| `benchmarks/` | Terminal-Bench 2.1、SWE-bench Verified | 外部数据。任务已下载到 `~/.cache/harbor/tasks`（61 MB），**不进 git**；配置里 pin commit |
| `baselines/` | `H₀`（Terminus-2） | 被测对象 |
| `tools/rrsi/` | 补丁 + dataset pin + SETUP | RRSI 本体在仓库外 |

### 为什么 R2 不约束 benchmarks/ 和 baselines/

R2（`rise` 不得 import `rrsi`）约束的是**测量代码**，不是**被试代码**。

- 测量代码 import 了 RRSI → 度量被它的数据结构定义 → 独立性丧失
- 被试代码就是拿来跑的 → 它长什么样不影响测量的独立性

**一句话：`baselines/` 和 `benchmarks/` 里的是被试，不是依赖。**

### 四个 baseline：已放弃（2026-09-25 决定）

原计划从 RRSI 移植 Meta-Harness / AHE / TTHE / HarnessX 四个 baseline。
**核实后发现不可行，且不必要：**

**不可行**：RRSI 仓库里**没有**这四个 baseline 的实现。全仓库检索只命中 1 处无关的注释。
论文 Appendix B 对每个方法的描述**只有一段话**，例如 AHE 的全部内容：

> *"AHE uses an observability-driven evolution loop for coding-agent harnesses. It organizes harness
> components, execution experience, and edit outcomes into explicit representations so that an
> evolving agent can diagnose failures, propose changes, and evaluate the effects of previous
> edits."*

**这是摘要级别的文字，没有实现，也没有伪代码。** 那四个 baseline 是作者自己在论文里跑的，
代码从未公开。要复现只能按各自的原始论文从零实现——工作量以周计。

**不必要**：我们只需要**进化轨迹**，而 RRSI 自己的轨迹就能提供。四个测量里：

- `Rule locus` —— 已由代码结构决定，零成本
- `L`（补全天花板）、`r_t`、D-test —— 只需要**一份**进化轨迹

四个 baseline 是"锦上添花"，不在关键路径上。**放弃它们不损失任何一条测量。**

### RRSI 的搜索环：不重建，直接用上游

`rrsi/loop.py`（`Run` 类，约 530 行核心逻辑）**用上游原版**，不重建：
重建没有收益，反而会让"我们的实现 vs 他们的实现"变成混淆变量。

### `Rule locus` 测量的特殊要求

`Rule locus` 需要判断每条编辑落在**搜索空间**还是**搜索规则**上。RRSI 的搜索规则是显式
参数表（`rrsi/rrsi.py:61-62`）：

```python
OVERRIDES = ["T", "k", "m", "b_min", "b_max", "w", "m_draft", "delta", "delta_z",
             "beta0", "beta1", "w_s", "w_c", "w_n", "n_prune", "eval_parallel"]
```

**这个测量不需要跑实验**，因为可编辑面由代码结构决定：`rrsi/loop.py:89` 把候选编辑的
diff 范围钉死在 `domains/<name>/<harness_path>`（coding 域是
`third_party/harbor_terminus2`），而搜索参数在 `rrsi/config.py` 与 `domains/*/rrsi.json`
里，**物理上不在可编辑面内**。加上 `rrsi/components.py` 的组件集 `K` 固定为 9 个
（`prompt`/`control_flow`/`config`/`output_plumbing`/`context_mgmt`/`client_tool`/`skill`/
`memory`/`subagent`），**全部是改 harness**。

⇒ 结论：**现有方法在结构上不可能修改自己的搜索规则。**

`rise/artifacts/` 里需要**显式建模那张参数表**，以便从产物中确认编辑落点。
**这仍然是"只读文件"，不违反 R2。**

⚠️ 这也意味着 `rise/artifacts/` 必须理解 RRSI 的**产物 schema**（字段名、JSONL 布局）。
这是允许的，也是不可避免的——但要在论文里明确披露：**我们读了它们的记录格式，
没有读它们的判定逻辑。** 这条界线必须画清楚，否则 R2 会被认为没有实质约束。

---

## 6. 领域模型

RISE 的核心实体，按依赖顺序：

```
Edit           一次自我修改：{component, hypothesis, diff, ΔS, ΔC, verdict}
                来源：被测系统自己的记录（RRSI 的 history.py 已逐条产出）
                  ↓
Move           已发表组件的**可执行**表示：{源码/补丁, 目标 harness, source_paper}
                构造方式：从已发表工作里抽出单个组件，做成能应用到任意 harness 的编辑
                  ↓
MoveDictionary M = {m_1..m_k}   ← 本工作新增。文献里没有这个东西
                  ↓
MoveVector     v(m) ∈ R^|probe|：单个 move 在探测任务集上的增益向量
                实测得到（不是估计）
                  ↓
SparseResidual r_t = min_{Σ|a_i|<=s} || v(e_t) − Σ a_i·v(m_i) ||
                ← 这是"新"的**可计算**定义，也是本工作的技术核心
```

四个测量：

| 测量 | 定义 | 分离出什么 |
| --- | --- | --- |
| **Completion ceiling `L`** | 把 M 全部搬到 H₀ 上得到的分数 | 补全能达到的上界 |
| **Sparse residual `r_t`** | 上式 | 单个提案中无法由已知机制解释的部分 |
| **Held-out move** | `v_H*(m*)` vs `v_H₀(m*)`，`m*` 演化期间扣下不给 | **不需要估计效应量**，只需方向 → 对分辨率要求低一个量级 |
| **Rule locus** | 每条编辑落在**搜索空间**还是**搜索规则**上 | 被测系统在结构上有没有能力做 RSI |

`Rule locus` 可直接计算：RRSI 的搜索规则是一张显式参数表
（`RRSI/rrsi.py:61-62` 的 `OVERRIDES = [T, k, m, b_min, b_max, w, m_draft, delta, delta_z,
beta0, beta1, w_s, w_c, w_n, n_prune, eval_parallel]`）。落在这些键上的编辑 = 改搜索规则。

**预测（待检验，不是结论）：这个计数为 0。** 若为 0，则结论是结构性的——
现有方法改的始终是搜索**空间**，从未碰过搜索**规则**。

---

## 7. 三个必须在跑之前钉死的东西

**这是本工作区别于"边跑边解释"的唯一保证。**

1. **判据表** —— 六个判据（曲线形状、update-val vs held-out、跨模型迁移、
   有无文献外机制、是否改搜索过程、轮次间是否复利），以及每个判据的
   补全signature / RSI signature。**先写进文档，再跑。**
2. **`M` 的构造规则** —— 哪些组件算"已发表"、从哪些论文抽、抽到什么粒度。
   这个定义一旦跑完再改，`r_t` 就没有意义了。
3. **探测任务集** —— 用「同族密集采样 + 配对比较」代替绝对分数，绕开分辨率问题
   （PAST 上 5/7 个 family 只有 2 个 episode，每集值 0.5，噪声 ±0.15）。

---

## 8. 实施顺序

| 步 | 内容 | 依赖 | 状态 |
| --- | --- | --- | --- |
| 0 | 复现可行性核查 | — | ✅ 已完成 |
| 1 | TB2.1 本地 registry + 任务下载 | — | ✅ 已完成（89 任务在 `~/.cache/harbor/tasks`） |
| 2 | 四处 provider/dataset 改造，跑通 `smoke` | 1 | ⬜ |
| 3 | 建立 `src/rise/` 骨架 + `test_rise_boundaries.py`（R1/R2/R3） | — | ⬜ |
| 4 | 判据表 + `M` 构造规则 + 探测任务集设计，**落文档** | — | ⬜ |
| 5 | `artifacts/` 读 RRSI 产物（先只读不测） | 3 | ⬜ |
| 6 | `MoveDictionary` + `MoveVector` 实测 | 4, 5 | ⬜ |
| 7 | 跑 baseline，确认 H₀ 有改进空间且可重复 | 2 | ⬜ |
| 8 | 四个测量 + 三臂 | 6, 7 | ⬜ |

⚠️ 第 4 步必须在第 6 步之前完成，且**第 4 步一旦完成就不许再改**。
