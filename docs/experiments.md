# RSIMem 实验路线

本文将研究材料中的问题与仓库现有实验入口对应起来。系统分层和两套研究草案见 [项目概览](overview.md)，安装与文档导航见 [文档目录](README.md)。实验顺序是当前的执行建议，论文最终主问题、评价指标、任务划分和统计方案仍需确定。

## 要回答什么问题

| 研究问题 | 要比较的条件 | 主要观察 |
| --- | --- | --- |
| 持久化的作用 | 同一任务序列下有、无跨任务持久化 | 后续任务表现、记忆的写入与使用、任务及资源开销 |
| 失败发生的位置 | 候选形成、写入、检索、注入和使用各环节的证据 | 可定位的失败、证据不足的案例和定位错误 |
| 反馈是否支持更新 | 固定任务、模型和更新方法，改变更新器可见的反馈 | 诊断和更新方向、后续任务表现、留出任务泛化 |
| 多轮更新能否持续改进 | 保存多个策略或记忆版本，在固定留出任务上逐轮比较 | 各版本收益、退化、更新成本和回滚 |
| 上下文与记忆协同 | 同一后端的原生策略和协同控制策略 | 任务质量、模型与工具调用、写入检索及控制开销 |

前三项可为反馈充分性研究提供逐层证据。最后一项对应上下文与记忆协同及成本草案。两套草案的最终关系尚未确定。语义、情景和程序性记忆的比较需要考虑各后端暴露的实际能力及证据覆盖。

## 现有可执行入口

以下命令从仓库根目录执行，使用项目 Python 3.11 环境。执行模型实验前先按 [运行说明](getting-started.md) 配置环境、Docker 和模型服务。实际模型及端点以 `configs/agents.yaml` 为准。

### 离线配置与验证

```bash
.venv/bin/python -m experiments.adamem.feedback_channel_matrix \
  --channels terminal_outcome,trajectory \
  --output outputs/feedback_matrix.json
```

该命令仅生成加一和留一的反馈条件清单。当前 AdaMem 适配器有 `terminal_outcome`、`trajectory` 两类反馈生产者。生命周期、来源关联、反事实等条件需要先接入对应数据生产者并核查是否到达更新器。

```bash
.venv/bin/python -m pytest -q tests
```

此前 Python 3.11 的完整离线测试结果为 1951 通过、60 跳过。测试验证了代码契约和模拟路径，真实服务及多轮实验仍需运行。

### SM01 持久化 smoke

```bash
./scripts/run_luna_smoke.sh
```

该脚本使用 `memory_ability/SM01_preference_adoption`，运行带持久化与无持久化的配对条件，关闭 LLM judge，并生成 `sequence_comparison.json`、`ledger.jsonl` 和 `audit.json`。它调用模型服务并产生费用。结果保存在 `outputs/smoke/`，一次 smoke 的目的在于核验路径和产物，后续研究还需要独立重复与留出评估。

已有运行可使用以下命令检查请求级用量账本。`RUN_DIR` 指运行生成的目录。

```bash
.venv/bin/python -m rsimem.cli.audit RUN_DIR
```

### 基线和 AdaMem 实验入口

- `experiments.base_memory.base_memory_formal_launcher` 提供基线的 manifest 固定、批次执行、审计及 family 汇总入口。
- `experiments.adamem.hermes_native_formal_cli` 提供 HermesNative 与 AdaMem 比较的 manifest、物化、执行和汇总入口。其中 `materialize` 是无模型调用的准备步骤，`run` 调用服务。
- `experiments.adamem.adamem_launcher` 与 `experiments.adamem.adamem_validation_launcher` 提供 AdaMem 单次和验证运行入口。
- `experiments.replicate_batch` 和 `experiments.replicate_batch_audit` 提供重复运行和审计代码。

用 `.venv/bin/python -m 模块名 --help` 查看各入口所需参数。正式运行依赖对应 manifest、配置、基准路径与服务，入口存在和参数可解析无法单独证明完整研究闭环已经复现。`scripts/run_luna_rsimem_matched.sh` 仍引用已迁移的旧模块路径，需修复并验证后使用。

### 汇总

`experiments.analysis.main_table` 读取 PAST-Bench 的 `v2_ability_report.json`，按基准声明的 `primary_ability` 生成 method × ability 表。报告缺失值会显示为 `—`。输入需要来自实际完成并审计的运行，可按以下格式指定。

```bash
.venv/bin/python -m experiments.analysis.main_table \
  --run METHOD=PATH_TO_V2_ABILITY_REPORT.json
```

## 建议执行顺序

1. 明确本轮研究问题、任务划分、反馈条件、固定组件及可用预算。记录代码版本、模型和服务配置。
2. 执行离线测试和反馈条件清单生成，核对每个条件实际能提供的证据。检查历史实验产物中可访问的部分及其身份。
3. 使用 SM01 配对 smoke 检查持久化、轨迹、账本和审计输出。确认执行环境与产物完整后，再扩展任务和重复次数。
4. 选择语义记忆切片，建立固定基线，并为 outcome 与 trajectory 条件准备一致的任务和预算。检查反馈是否进入更新器，再比较诊断、更新和留出任务表现。
5. 根据研究定位，继续补齐生命周期等反馈生产者并扩展到其他记忆类型，或验证上下文退出控制及成本采集后开展同后端协同比较。
6. 保留运行配置、任务划分、轨迹、反馈载荷、版本、审计和汇总产物。正式报告前复核每个条件及缺失项。

## 历史结果与证据缺口

[历史实验结果](archive/legacy/current_experiment_results.md)记录了先前的正式运行和旧主表。表中使用的自定义四组分类已在该记录顶部标记作废，后续汇总使用基准原生分组。被清理的原 `outputs/` 中，三组历史实验的可读取文件已复制到本机 `../RSIMem-research-materials/recovered_outputs/` 并逐文件校验。源目录仍有大量受权限限制的文件，具体缺口见其中的 `RECOVERY-verification.json`。历史数字需要结合对应协议与完整产物逐项核对。

已恢复的代码包含生命周期事件、证据隔离、记忆适配、成对持久化和成本计量组件。当前尚需通过真实运行验证完整反馈消融、多轮更新和留出泛化，也需分别核查不同记忆类型与成本指标的观测覆盖。
