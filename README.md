# RISE

RISE（Recursive Improvement Source Evaluation）研究智能体 harness 的演化过程。这里的 harness 是执行任务时组织模型和工具的程序。项目关注一个问题，允许系统修改生成候选方案的方式后，它能否更有效地改进自己。

仓库包含执行任务的 harness、提出修改的 proposer、控制和评估修改的 runner，以及研究设计与测量代码。当前结果以离线功能验证为主，真实实验与归因仍待完成。第一次接触项目，请先阅读 [项目入门指南](docs/guide.md)，其中用一次具体的演化过程解释架构、四组实验和下一步工作。

## 离线快速开始

需要 Python 3.11 或更新版本。在仓库根目录执行：

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
python tools/dry_run_loop.py
python -m pytest -q
```

`dry_run_loop.py` 在临时目录中运行确定性的模拟 proposer 和评分器，检查两种可编辑范围、越界拒绝、失败回滚和人为设定的 deficit 价格。结尾应显示 `dry run passed`。它不访问网络，也不执行真实 benchmark，模拟分数不是实验结果。

分析已有 RRSI 记录可使用 `rise-report path/to/history.jsonl`。该命令输出编辑落点和被测系统可编辑范围的 JSON 报告，无可测编辑时比例为 `null`。它只读取记录，不执行演化或生成实验数据。

执行 `rise-corpus` 可审计内置文献数据的单位。当前数据存在未声明单位和非比率指标，不能直接合并作定量分析。

## 阅读路线

- [项目入门指南](docs/guide.md)从研究问题出发，解释一次运行、实验对照和目前的实现缺口。
- [架构与代码入口](docs/rise_architecture.md)介绍组件职责、数据流、编辑边界和源码位置。
- [功能与测量](docs/measurement.md)介绍研究工具、输入输出和可支持的结论。
- [研究协议与证据](docs/research_protocol.md)介绍对照设计、测量、待验证假设及论文材料的定位。
- [安装与运行](docs/live_runs.md)介绍离线使用、校准、真实运行及产物保存。
- [RRSI 配置](tools/rrsi/SETUP.md)介绍外部被测系统的安装、补丁与运行。
- [历史研究文档](docs/history/README.md)保留此前的设计、实验记录和研究决策，并链接整理前的完整文档。

历史 RSIMem 提案和论文草稿保存在原工作区本机、仓库外的同级目录 `RSIMem-research-materials/`，GitHub 检出不包含这些材料。它们描述记忆反馈研究，可作为研究背景，不能作为当前 RISE 实验的结果。
