# RSIMem

RSIMem 是研究智能体通过外部记忆持续改进的实验与评估项目。当前研究材料关注语义、情景和程序性记忆的生命周期，以及不同来源和粒度的反馈能否支持可靠、可归因、可泛化的记忆更新。另一份草案关注上下文管理与长期记忆的协同及完整生命周期成本。两者的最终关系尚待确定。

第一次了解项目，请先阅读 [RSIMem 研究与架构指南](docs/rsimem_guide.md)。指南用一条记忆从形成、写入、检索、注入到使用和反馈的路径解释系统，并介绍现有组件、实验设计、证据状态与下一步研究问题。

## 代码地图

| 目录 | 内容 |
| --- | --- |
| `src/rsimem/` | 生命周期契约、记忆系统适配、Hermes 宿主、基准接入、证据记录和评估 |
| `experiments/` | 基线、AdaMem 和重复实验的协议与执行入口 |
| `configs/`、`scripts/` | 运行配置、启动与检查脚本 |
| `benchmarks/past-bench/` | 项目使用的 PAST-Bench 和 Hermes 代码及其许可 |
| `src/rise/`、`harness/`、`proposer/` | RISE harness 演化研究及其测量工具，相关内容见 [RISE 架构](docs/rise_architecture.md) |

## 安装与运行

RSIMem 的 PAST-Bench 和 Hermes 运行路径使用 Python 3.11。以下为整理前的安装方式，网络访问及依赖解析取决于本机环境。

```bash
uv venv --python 3.11 --seed .venv
uv pip install --python .venv/bin/python -e './benchmarks/past-bench[mock,sandbox,dev]' -e ./benchmarks/past-bench/agents/hermes-agent -e '.[test]'
.venv/bin/python -m pytest -q tests
```

需要实际模型服务的 SM01 配对 smoke 使用 Docker sandbox 和模型服务，调用会产生费用。启动 Docker 后，在仓库根目录构建 sandbox 镜像，并将凭据导出到 shell，再运行脚本。

```bash
(cd benchmarks/past-bench && ../../.venv/bin/past-bench build-image --kind sandbox)
export GPT_LUNA_API_KEY=你的密钥
./scripts/run_luna_smoke.sh
```

脚本运行持久化与无持久化条件，生成用量 ledger 和 audit，结果写入被 Git 忽略的 `outputs/smoke/`。当前 `hermes-luna` 配置的实际模型是 `gpt-5.6-terra`，模型和端点以 [agents.yaml](configs/agents.yaml) 为准。变量模板见 [.env.example](.env.example)，脚本读取已导出的环境变量。[历史 smoke 记录](docs/archive/smoke_20260820.md)反映当时的模型设置。若需 RISE 的 Harbor live 依赖，请使用独立环境，相关入口见 [RISE 运行指南](docs/live_runs.md)。

## 文档导航

- [RSIMem 研究与架构指南](docs/rsimem_guide.md)介绍研究问题、系统闭环、代码功能、实验计划及尚待确认的方向。
- [RSIMem 架构](docs/architecture.md)、[记忆适配器](docs/memory_adapters.md)、[生命周期控制器](docs/lifecycle_controller.md) 和 [用量计量](docs/usage_accounting.md)保留整理前的技术设计。
- [基准选择](docs/dataset_selection.md)、[主表设计](docs/main_table.md)、[实验协议目录](experiments/README.md)及 [历史实验结果](docs/history/current_experiment_results.md)提供实验背景。
- [文档总索引](docs/README.md)和 [历史文档索引](docs/history/README.md)提供原始研究进展、实验记录和整理前完整 Git 版本。

技术设计和历史记录反映编写时的状态，部分计划、路径和结论需要对照当前代码核查。先前清理移除了本地 `outputs/`。其他工作区中与三组历史正式实验对应的产物已部分备份到 `../RSIMem-research-materials/recovered_outputs/`，其中存在权限造成的缺口。历史表格仍需结合原始产物与协议逐项复核。

用户提供的研究草稿保存在本机 `external_docs/`，同时保留同级备份 `../RSIMem-research-materials/external_docs/`。该目录已由 Git 忽略，GitHub 检出不含草稿。
