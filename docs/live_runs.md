# 真实运行与产物

真实实验需要 Python 3.12 或更新版本、Harbor、可访问的模型服务、固定的任务 registry、任务数据和可运行任务镜像的容器环境。Harbor 是可选依赖，安装方式为 `python -m pip install -e '.[live]'`。不同模型承担 proposer 与任务 policy，记录两者的模型名、服务配置和预算。校准和演化会产生模型调用及容器资源消耗。

`tools/rise_readiness_probe.py` 检查搜索模型凭据、服务和 JSON 输出，`--registry` 增加 registry 检查，`--container` 增加容器检查。搜索模型的变量为 `RISE_SEARCH_API_KEY`、`RISE_SEARCH_MODEL` 和 `RISE_SEARCH_BASE_URL`，检查脚本也接受 `GPT_LUNA_API_KEY`。任务 policy 使用 `RISE_POLICY_API_KEY`、`RISE_POLICY_MODEL` 和 `RISE_POLICY_BASE_URL`，默认值见 `harness/agent.py`。检查使用真实网络请求，成功仅说明检查覆盖的环节可用。

校准示例，运行前确认任务数据和镜像可用，以及调用预算符合实验计划：

```bash
python tools/rise_readiness_probe.py --registry --container
python tools/calibrate.py --pool tools/rrsi/tb21_registry.json \
  --attempts 20 --held-out 30 --out runs/calibration.json
```

校准默认调用 Harbor。已有逐任务计数可通过 `--scores` 重放筛选，格式和参数参见 `tools/calibrate.py --help`。校准结果需确认足够的已判定任务并冻结分割，未完成的任务和异常要保留为未测量。样本不足时应如实报告，避免按候选结果重新选择任务。

当前演化循环通过 `harness.runner.loop.run`、`proposer.propose.Proposer` 和 `harness.runner.harbor_score.HarborScorer` 的 Python 接口组合，仓库尚无完整正式实验的命令行启动器。调用者需要提供隔离的候选树、固定任务集与评分器，并保存每次运行的轨迹。

真实实验需保存配置、代码版本、registry pin、任务划分、每次提案与拒绝、接受和回滚、逐 trial 结果、异常及评估目录。Harbor 的 job 目录可能包含任务指令、模型响应、工具输出及敏感环境信息。凭据放在环境变量或本地未跟踪文件中，分享前审查并移除敏感信息，保留可审计的结果和必要的来源信息。`outputs/`、`logs/` 和 `runs/` 已被 Git 忽略。

RRSI 上游复现及 registry 的具体说明见 `tools/rrsi/SETUP.md`。该流程生成供测量层读取的被测系统轨迹，环境依赖与当前自有 harness 的试验应分别记录。
