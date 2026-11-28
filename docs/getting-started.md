# 安装与运行

本指南从仓库根目录执行命令，介绍 RSIMem 的 Python 环境、离线检查和 PAST-Bench SM01 配对 smoke。研究问题和系统结构见 [RSIMem 研究与架构指南](overview.md)。

如需在现有客户端使用记忆，参见 [Claude Code 接入](reference/claude-code.md)和 [Codex CLI 接入](reference/codex.md)。这两条路径可以单独安装项目包，具体命令见各自指南。

## 1. 安装

RSIMem 的 PAST-Bench 和 Hermes 路径使用 Python 3.11。需要 `uv`、可用的 Python 3.11，以及安装依赖时的网络访问。

```bash
uv venv --python 3.11 --seed .venv
uv pip install --python .venv/bin/python \
  -e './benchmarks/past-bench[mock,sandbox,dev]' \
  -e ./benchmarks/past-bench/agents/hermes-agent \
  -e '.[test]'
```

上述命令安装仓库中的 PAST-Bench、Hermes 和项目测试依赖。脚本使用固定路径 `.venv/bin/past-bench`，因此运行 smoke 前需在仓库根目录完成安装。

## 2. 离线检查

```bash
.venv/bin/python -m pytest -q tests
uv pip check --python .venv/bin/python
```

测试覆盖记忆组件、生命周期、宿主、实验和 RISE 相关代码。查看跳过原因可运行 `.venv/bin/python -m pytest -q -rs tests`。此前用 Python 3.11、PAST-Bench 和 Hermes 所需依赖执行完整测试，结果为 1951 项通过、60 项跳过。测试结果应以当前环境的实际输出为准。

可生成终局结果与轨迹反馈通道的消融配置清单。

```bash
.venv/bin/python -m experiments.adamem.feedback_channel_matrix \
  --channels terminal_outcome,trajectory \
  --output outputs/feedback_matrix.json
```

该命令生成实验条件清单，不调用模型或执行实验。

## 3. 运行 SM01 配对 smoke

此入口使用 PAST-Bench 的 `memory_ability/SM01_preference_adoption`，对比持久化与无持久化条件。它需要正在运行的 Docker、sandbox 镜像以及可访问的模型服务，会产生模型调用费用。

当前 [agents.yaml](../configs/agents.yaml) 中的 `hermes-luna` 配置使用 `gpt-5.6-terra` 和配置文件指定的端点。实际模型及端点以配置文件为准。运行前确认服务、模型和凭据与该配置匹配。

```bash
(cd benchmarks/past-bench && ../../.venv/bin/past-bench build-image --kind sandbox)
export GPT_LUNA_API_KEY=你的密钥
./scripts/run_luna_smoke.sh
```

[.env.example](../.env.example) 列出可用变量。脚本从进程环境读取 `GPT_LUNA_API_KEY`，需要将它导出到 shell。`PAST_BENCH_PROXY` 可选，用于指定本地 HTTP 代理。`PAST_BENCH_ROOT` 可选，用于覆盖默认的仓库内 PAST-Bench 目录。

脚本启用 sandbox、`--compare-no-persistence` 和 `--no-judge`。它关闭 LLM judge，并使用 `configs/past_bench_luna_smoke.yaml` 中的运行设置。该 smoke 检查单个任务族的执行和证据路径，正式研究还需要按实验协议运行相应对照和留出评估。

## 4. 查看输出与审计

每次运行的目录由脚本打印，位于 `outputs/smoke/hermes_luna_sm01/<时间戳>/`。成功完成 PAST-Bench 执行后，脚本继续生成以下文件。

| 文件 | 用途 |
| --- | --- |
| `sequence_comparison.json` | PAST-Bench 配对运行的比较结果 |
| `ledger.jsonl` | 从轨迹和运行证据整理出的事件与资源用量账本 |
| `audit.json` | 对运行轨迹、用量和证据一致性的审计报告 |

查看 `audit.json` 中的 `ok` 和 `issues`。审计失败时脚本返回非零状态，可使用以下命令重新检查已有运行。

```bash
.venv/bin/rise-audit "$RUN_DIR"
```

将 `RUN_DIR` 设置为脚本打印的实际运行目录。`outputs/` 被 Git 忽略，运行产物需要单独保存。先前清理移除了工作树内的旧输出，已从其他工作区部分恢复的历史产物及权限缺口见研究指南。
