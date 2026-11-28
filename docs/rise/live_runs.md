# 使用与运行指南

本指南从仓库根目录执行命令。项目支持离线测试、读取 RRSI 的现有轨迹、任务校准，以及通过 Python 接口运行演化循环。真实实验需要模型服务、Harbor 和容器环境，并会产生模型调用、计算与存储开销。

## 1. 安装与离线检查

基础包需要 Python 3.11 或更新版本。真实 Harbor 运行需要 Python 3.12 或更新版本。

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
python tools/dry_run_loop.py
python -m pytest -q
```

`dry_run_loop.py` 在临时目录使用模拟 proposer 和评分器，输出两种编辑范围的轨迹、拒绝写入、回滚以及人为设定的 deficit 价格。最后应显示 `dry run passed`。这一步不调用模型，打印的分数只用于验证程序行为。

使用以下命令安装 Harbor 并检查 agent 接口。

```bash
python -m pip install -e '.[live]'
python tools/check_agent_contract.py
```

这项检查验证 agent 能被 Harbor 导入和实例化。真实任务还需要模型服务、固定 registry、任务数据、Docker 和可运行的任务镜像。

## 2. 读取现有轨迹

`rise-report` 读取 RRSI 的 `history.jsonl`，每行一个 JSON 对象。它按组件和 diff 对编辑落点分类，输出记录数、已测量数、各类计数、搜索规则占比及被测系统的结构性可编辑范围。`delta_S` 非空的记录视为已测量。没有已测量编辑时，`search_rule_share` 为 `null`。

下面的输入仅用于演示文件格式和命令，不代表实验数据。

```bash
cat > /tmp/rise-example-history.jsonl <<'JSONL'
{"t": 0, "edit_id": "example", "component": "prompt", "diff": "change prompt", "delta_S": 0.1, "outcome": "accepted"}
JSONL
rise-report /tmp/rise-example-history.jsonl
rise-report /tmp/rise-example-history.jsonl --indent 0
rise-corpus
```

`rise-corpus` 审计内置文献数据，输出可比较性与单位状态。当前 559 行中 554 行未声明单位，5 行不是比率，在核实来源前不能合并作定量解释。`rise-report` 读取的是 RRSI 格式记录，演化循环 `Trajectory.as_dict()` 的输出使用另一种格式。

## 3. 真实运行的准备

在 Python 3.12 环境中安装 `.[live]`，确认 `harbor` 在 `PATH` 中，并准备 Docker 和任务镜像。为搜索 proposer 和任务 policy 分别设置支持 chat completions 的服务。下面的占位值应换成实际配置，密钥通过本地环境注入。

```bash
export RISE_SEARCH_BASE_URL=https://your-search-endpoint/v1
export RISE_SEARCH_MODEL=your-search-model
export RISE_SEARCH_API_KEY=your-search-key
export RISE_POLICY_BASE_URL=https://your-policy-endpoint/v1
export RISE_POLICY_MODEL=your-policy-model
export RISE_POLICY_API_KEY=your-policy-key

python tools/rise_readiness_probe.py --registry --container
python tools/check_agent_contract.py
```

readiness 检查搜索模型凭据、服务与 JSON 输出，`--registry` 增加本地 registry 检查，`--container` 增加容器检查。它接受 `GPT_LUNA_API_KEY` 作为搜索密钥的备用变量。检查使用真实网络请求，其成功覆盖检查过的环节，policy 服务与完整实验仍需单独验证。policy 默认模型和地址见 `harness/agent.py`，正式运行应显式记录所有配置。

本仓库的 registry 标识为 `terminal-bench@terminal-bench-2-1`，列出 89 个任务并固定任务仓库提交。以下命令可检查 registry。

```bash
harbor datasets list --legacy --registry-path tools/rrsi/tb21_registry.json
```

## 4. 校准任务并冻结划分

先使用未演化的基础 harness 测量任务，再按基准区间筛选并分配 held-in 与 held-out。以下命令会对整个 registry 的每个任务调用 Harbor，运行前应核算预算。

```bash
python tools/calibrate.py --pool tools/rrsi/tb21_registry.json \
  --attempts 20 --held-out 30 --minimum-held-in 20 \
  --out runs/calibration.json
```

程序使用逐 trial 结果统计成功数，错误任务记为未测量，Wilson 区间跨越筛选边界的任务记为未决。输出记录原始计数、区间、选择和划分。合格任务不足时仍写出结果，退出码为 2。校准范围是暂定设计选择，其文献依据仍需单位核验。

已有计数可以通过 `--scores` 离线重放筛选。键为 `数据集标识|任务名`，值为 `successes` 和 `trials`。下例仅演示格式，用一条模拟记录完成最小划分。

```bash
cat > /tmp/rise-example-scores.json <<'JSON'
{"terminal-bench@terminal-bench-2-1|adaptive-rejection-sampler": {"successes": 50, "trials": 100}}
JSON
python tools/calibrate.py --pool tools/rrsi/tb21_registry.json \
  --scores /tmp/rise-example-scores.json --held-out 0 --minimum-held-in 1 \
  --out /tmp/rise-example-calibration.json
```

正式研究需在比较前固定足够的已判定任务、划分、数据版本、模型、随机性、预算与分析规则。留出任务不参与候选选择。参数详见 `python tools/calibrate.py --help`。

## 5. 通过 Python 接口运行单臂试验

仓库目前提供可组合的循环和评分器，尚无完整正式实验启动器。下面的例子建立独立候选目录，使用一个已知任务运行一轮 `PRODUCT-only`。先完成环境准备，再从仓库根目录执行。此例会发起真实模型和 Harbor 调用，任务和次数仅用于检查运行链路。

```bash
python - <<'PY'
import json
import os
import shutil
from pathlib import Path

from harness.runner.arms import Tree
from harness.runner.harbor_score import HarborScorer
from harness.runner.loop import render, run
from proposer.propose import Proposer
from rise.probe.layers import Arm

repo = Path.cwd()
run_dir = repo / 'runs' / 'pilot-product'
candidate = run_dir / 'candidate'
# mkdir 失败可避免覆盖已有试验。
candidate.mkdir(parents=True, exist_ok=False)
for relative in ('harness/prompt.md', 'proposer/prompt.md', 'proposer/strategy.json'):
    destination = candidate / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(repo / relative, destination)

tree = Tree(candidate)
proposer = Proposer(
    model=os.environ['RISE_SEARCH_MODEL'],
    base_url=os.environ['RISE_SEARCH_BASE_URL'],
    api_key=os.environ['RISE_SEARCH_API_KEY'],
    tree_root=candidate,
)
scorer = HarborScorer(
    registry=repo / 'tools/rrsi/tb21_registry.json',
    dataset='terminal-bench@terminal-bench-2-1',
    task_names=('adaptive-rejection-sampler',),
    attempts=1,
    jobs_root=run_dir / 'harbor-jobs',
)
trajectory = run(arm=Arm.PRODUCT_ONLY, tree=tree, proposer=proposer,
                 scorer=scorer, rounds=1)
(run_dir / 'trajectory.json').write_text(json.dumps(trajectory.as_dict(), indent=2))
(run_dir / 'scores.json').write_text(json.dumps(
    [score.as_dict() for score in scorer.results], indent=2))
print(render(trajectory))
PY
```

循环先评分初始候选，再依次提案、按 arm 写入、评分、接受或回滚。分数严格提升才接受。proposer 或轮次评分失败会终止并在 `trajectory.aborted` 中记录原因，轮次评分失败时回滚该轮。初始评分失败会直接抛出异常。`HarborScorer` 为每次评分建立独立 job，要求每个 trial 有有效 reward 和匹配候选 prompt 的摘要。它保存可读取评分的逐任务结果和 job 路径。

要运行 `+GENERATOR`，使用另一份独立候选目录，将 arm 改为 `Arm.PLUS_GENERATOR`。该范围可写 `harness/prompt.md`、`proposer/prompt.md` 和 `proposer/strategy.json`，`PRODUCT-only` 可写 `harness/prompt.md`。执行代码、评分和边界保持固定。真实成对比较还需要固定的多任务 held-in 集、重复运行、两臂相同条件及独立 held-out 评估。deficit 安装接口为 `harness.runner.loop.install_deficit(tree, target, replacement)`，示例见 `tools/dry_run_loop.py`。

当前接受规则按修改后的当次任务分数保留或回滚整组编辑。Harbor 在当次任务中使用 harness 提示词，生成器修改影响后续提案，因此该规则无法直接测出单独的生成器修改对后续搜索的贡献。仅将示例中的 arm 改为 `Arm.PLUS_GENERATOR` 可以检查调用链，正式比较前还需要设计跨后续提案的评估和归因。模拟 dry run 中生成器的分数由测试评分器人为设定。

`trajectory.json` 记录轮次分数、写入和拒绝数量、涉及的层与拒绝原因，`scores.json` 指向成功读取的评分及 Harbor job。当前循环不会自动保存完整提案内容、每次候选文件快照或全部运行配置。正式实验的调用者需要补齐这些记录，以及失败时的异常信息，才能重建和审计每次运行。

## 6. 保存和审查产物

保存代码提交、环境与依赖版本、registry pin、模型和预算、任务划分、每次提案、接受与回滚、逐 trial 结果、异常及评估目录。Harbor job 可能包含任务指令、模型响应和工具输出，分享前应审查敏感信息。凭据放在环境变量或本地未跟踪文件中。`outputs/`、`logs/` 和 `runs/` 已被 Git 忽略，可将经过审查的研究产物存入适合长期保存的位置。

RRSI 上游复现、补丁和 registry 的具体步骤见 [RRSI 运行指南](../../tools/rrsi/SETUP.md)。该流程生成供测量层读取的被测系统轨迹，环境依赖与自有 harness 的试验应分别记录。
