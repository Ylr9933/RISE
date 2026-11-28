# Codex CLI 接入

RSIMem 提供 `rsimem-codex` 命令，在启动一次 `codex exec` 任务之前从共享 SQLite 数据库检索语义记忆，并将命中的内容与任务一起发送给 Codex。数据库由 `rsimem-memory` 管理，可以与 Claude Code 接入共用。这个入口适用于非交互任务，交互式 Codex 会话需要通过其他接入机制提供记忆。

## 准备与运行

使用 Python 3.11 或更高版本安装项目，安装并登录 Codex CLI。

```bash
python -m pip install -e .
rsimem-memory --db /absolute/path/memory.sqlite3 add 'Prefer concise answers' --id preference
rsimem-memory --db /absolute/path/memory.sqlite3 list
rsimem-codex --db /absolute/path/memory.sqlite3 --prompt 'Use concise answers to explain the project' --cwd /absolute/path/project
```

Codex 输出的 JSONL 事件流原样写到标准输出，诊断信息写到标准错误。省略 `--prompt` 时从标准输入读取任务。`--namespace` 选择记忆命名空间，默认 `default`，`--limit` 设置最多检索条数，默认 5。`--codex` 可指定 Codex 可执行文件，重复使用 `--codex-arg=值` 可传入 `codex exec` 的参数。例如使用 `--codex-arg=--sandbox --codex-arg=read-only` 选择只读沙箱。

任务和记忆通过标准输入传给 `codex exec --json -`。Codex 自己的执行权限、模型配置和认证仍由 Codex 管理。原始事件流可能包含任务文本、工具调用和输出，保存或转发时应按实际内容处理。

## 记忆与事件

本地数据库持久化语义记忆。检索使用中文相邻双字和其他文字词项的字面匹配，只有命中的内容会加入提示。使用 `rsimem-memory` 的 `add`、`list`、`update` 和 `delete` 管理记忆，Codex 本次任务不会自动提取记忆并写回。

Python 调用方可以使用 `rsimem.hosts.codex.run_codex(runtime, prompt, run)`，传入 `MemoryRuntime` 和 `MethodRunIdentity`。返回的 `CodexRunResult` 包含退出码、原始标准输出、标准错误和转换后的规范事件。默认查询语义记忆，也可通过 `kinds` 指定已在 runtime 注册的记忆种类。命中内容作为用户提示中的参考资料提供，程序文件等辅助资源不会自动展开。

转换器识别会话开始、命令或 MCP 工具开始及完成、任务完成及失败事件。规范事件只保留类型、工具标识摘要和可用的 token 用量。它们是进程完成后的观测结果，无法在工具执行前拦截或修改调用。收到 `turn.completed` 后，runtime 记录记忆已通过用户提示注入。原始事件可在 `stdout` 中查看。事件转换不会提取上下文快照，也不会实现实验框架的完整宿主适配协议。

命令行入口输出原始 JSONL，规范事件返回给 Python 调用方。默认运行时没有持久化事件观察器，需要记录生命周期事件的调用方可自行提供观察器。

自动化测试使用模拟 Codex 可执行文件验证 SQLite 读取、提示传递和事件转换。实际模型调用依赖本机 Codex 的安装、登录和配置。
