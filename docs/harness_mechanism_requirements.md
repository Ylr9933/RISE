# 机制层需求:RISE 侧对被测 harness 的要求

Status: **需求文档,给 HarnessGrad 那个会话来实施**
Date: `2026-09-26`
依据:`src/rise/moves/catalogue.py` R1(20 条机制)、`src/rise/measure/axes.py`

---

## 0. 为什么写这份文档而不是直接改代码

两个会话同时在同一个 checkout 上工作,已经发生过一次覆盖:**未提交的
`harnesses/loop/mechanism*` 被还原,`harness.json` 被换成另一种结构。**
没有谁做错——两个人都在按自己的理解推进同一个仓库。

所以这里只写**RISE 需要什么**,实现交给持有那个仓库的会话。
边界也是这么定的:**RISE 是测量层,读产物;HarnessGrad 是执行平台,跑方法。**

---

## 1. 已经有了什么(核对过 2026-09-26)

`harnesses/loop/mechanisms.py` 现有两个机制,挂在两个边界上:

| 机制名 | 边界 | 成本 |
|---|---|---|
| `history_summary` | history(模型调用前) | 一次模型调用 |
| `output_truncation` | tool(工具结果入历史前) | 免费 |

**边界划分是对的,而且比我们原来的版本更干净**——两个边界是两种编辑面,
`output_truncation` 的中段省略也比单纯的头部截断更接近手工写法。

**问题不在质量,在于它们都是"开/关"型开关。**

---

## 2. 缺的两条,以及为什么缺了就没法做测量

要测的命题是:**两个机制是不是同一条轴。** 而"开/关"型开关无法回答它——
两个开关各自开一下,你只能得到"都有点用",得不到"它们是不是同一回事"。

**必须有共享同一目标、只在一点上不同的机制组。** 现有这两条不成组。

所以需要补两条,和 `history_summary` 构成一组三件:

| 机制 | 与 `history_summary` 的差别 | 它作为对照回答什么 |
|---|---|---|
| `oldest_turn_eviction` | **同样压缩历史,但不花模型调用** | 如果它和摘要测出同样的效果,**摘要那次调用是浪费** |
| `proactive_summarization_trigger` | **同样摘要,但只在剩余空间低于阈值时做** | 区分"摘要有用"和"每步都摘有用" |

**这三条是设计出来的对照,不是三个独立条目。** 缺任何一条,那一组对照就散架:

* 缺 `oldest_turn_eviction` → 无法判断摘要效果是不是"历史变短"本身带来的
* 缺 `proactive_summarization_trigger` → 无法判断成本差异来自"做不做"还是"做几次"

**这正是粗粒度组件标签会抹掉的东西**:RRSI 把这三件事都记成 `context_mgmt`。

---

## 3. 具体接口要求

### 3.1 每条机制必须能独立开关

`mechanisms.json` 的 `enabled` 列表就是接口,现在已经是了。

### 3.2 名字要对上字典

RISE 的字典(`src/rise/moves/catalogue.py`)是响应矩阵的行标签。
**机制名与字典条目名不一致,测量结果就无法回填。**

**已对齐(2026-09-26)**:字典原先把自己的摘要机制叫 `conversation_summarization`,
而实现里叫 `history_summary`——**同一个机制两个名字,正好是这份文档要消除的那种冗余。**
已让字典服从实现的命名,`output_truncation` 同理。

**仍缺两条**:

```
oldest_turn_eviction
proactive_summarization_trigger
```

这两条记在 `src/rise/moves/catalogue.py` 的 `NOT_YET_IMPLEMENTED` 里,并由测试保证
它和字典、和实现三方一致:字典列了但没实现 → 会被测成"这个机制没用";
实现了但字典没有 → 会凭空造出"无法解释的残差"。**两个方向都有测试守着。**

⚠️ **反向约束**:如果实现了字典里没有的机制,**它测得的效果会变成"无法解释的残差"**
——也就是凭空制造出我们要找的那个东西。已有一条测试守着这个方向
(`tests/rise/test_mechanisms.py::test_every_registered_mechanism_is_named_in_the_dictionary`)。

### 3.3 每次机制触发的计数必须进轨迹

`history_summary` 花的是模型调用,那是它的成本。需要轨迹里能读到:

```json
{"mechanisms": ["history_summary"], "summariser_calls": 3, "final_history_chars": 8123}
```

**理由**:一个看起来免费、实际不免费的机制,会污染字典 `cost` 字段要做的那个对比。

### 3.4 未启用的机制必须是恒等变换

现有实现满足(直接 `return messages`)。这条要保住:
**未启用时若仍有任何改动,"base harness" 就不是一个确定的基线。**

---

## 4. RISE 会怎么用它

阶段 0 可行性实验(3–5 个机制 × 30 个任务):

```
对每条机制 m,测 Δ(m, t) = 装了 m 的 harness 在任务 t 上的分数
                            − 未装的 harness 在任务 t 上的分数
    → 响应矩阵 R[机制][任务]
    → rise.measure.axes.analyse(R)
    → 轴数、冗余比、同轴分组
```

**这一步的判据是**:三条 `context_mgmt` 机制的响应向量**必须不是两两成比例的**。

如果它们在人造任务上就完全共线,说明**这个量级测不出差异**,整个探测任务集的规模
和机制粒度都要重设计——**这是整个设计里风险最高的一步,所以要最先做。**

---

## 5. 还有一个 RISE 侧必须自己解决的问题

**这些机制需要"会被撑爆的上下文"和"会变长的输出"才测得出差异。**
现在的底座是 mock 后端 + 8 道人造题,两个条件都不满足。

所以阶段 0 之前需要:**一批故意会产生长历史、长输出的任务**(例如输出上千行
文本、然后需要从中取一个数)。**这是 RISE 侧的工作,不是平台侧的。**
