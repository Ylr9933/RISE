# RSIMem

RSIMem 研究智能体如何通过外部记忆持续改进。项目关注语义、情景和程序性记忆的生命周期，以及反馈如何支持记忆更新和留出任务上的改进。研究材料中还有上下文与长期记忆协同及成本的草案，两者的最终关系仍待确定。

## 从这里开始

- [项目总览](docs/overview.md)介绍研究问题、记忆生命周期和当前研究状态。
- [RSIMem v1 方法与验证方案](docs/rsimem_v1.md)介绍 v1 多表面记忆进化方法、消融设计与新模型三阶段验证命令。
- [系统架构](docs/architecture.md)介绍组件职责、数据流和代码入口。
- [安装与运行](docs/getting-started.md)介绍环境、离线验证、模型运行和产物。
- [实验路线与证据](docs/experiments.md)介绍实验对照、现有入口和结果的可核验范围。
- [文档导航](docs/README.md)提供专题设计和历史记录的入口。

## 代码目录

| 目录 | 内容 |
| --- | --- |
| `src/rsimem/` | 记忆系统、生命周期、宿主、基准接入和评估 |
| `experiments/` | 基线、AdaMem 和重复实验协议 |
| `configs/`、`scripts/` | 配置、运行和检查脚本 |
| `benchmarks/` | PAST-Bench、Hermes、tau2-bench 等基准与适配 |
| `tests/` | RSIMem 记忆系统、生命周期、宿主与实验测试 |

用户提供的研究草稿位于本机 `external_docs/`，同级目录 `../RSIMem-research-materials/` 还保存草稿和部分恢复的实验产物。草稿和产物不纳入 Git。历史记录中的计划和数字需要结合其日期、原始产物与实验协议理解。
