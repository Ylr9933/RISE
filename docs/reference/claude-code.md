# Claude Code 接入

Claude Code 通过 `UserPromptSubmit` 命令钩子把用户提示词传给 RSIMem。RSIMem 从本地 SQLite 语义记忆中检索相关内容，并通过 Claude Code 的 `additionalContext` 提供给当前会话。这个接口与 Claude Code 的运行进程解耦，也可以与 Codex 接入共用同一个记忆数据库。

## 安装与记忆管理

在项目环境中使用 Python 3.11 或更新版本安装 RSIMem。

```bash
python -m pip install -e .
command -v rsimem-claude-hook
command -v rsimem-memory
```

选择一个数据库路径，然后写入和查看记忆。首次使用时数据库会自动创建。

```bash
rsimem-memory --db /absolute/path/memory.sqlite3 add 'Prefer concise answers' --id preference
rsimem-memory --db /absolute/path/memory.sqlite3 list
```

数据库路径应与钩子配置一致。`rsimem-memory --help` 提供更新、删除、命名空间等参数。

## 配置 Claude Code

将下面的 `UserPromptSubmit` 配置合并到项目的 `.claude/settings.json` 或用户级 `~/.claude/settings.json` 的 `hooks` 对象中。将命令中的可执行文件和数据库替换为本机绝对路径。钩子由 Claude Code 在自己的进程环境中启动，因此路径应指向已安装 RSIMem 的环境。

```json
{
  "hooks": {
    "UserPromptSubmit": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "/absolute/path/to/rsimem-claude-hook --db /absolute/path/memory.sqlite3"
          }
        ]
      }
    ]
  }
}
```

可在命令后追加 `--namespace NAME` 和 `--limit NUMBER`，默认分别为 `default` 和 `5`。向已有配置添加此项时保留原有钩子。路径含空格时需要在命令字符串中加 shell 引号。

发送包含记忆关键词的提示词即可触发检索。本地后端使用中文相邻双字和其他文字词项的字面匹配，匹配结果最多注入 10,000 个字符，无法完整放入的记忆会跳过。没有命中时钩子返回空 JSON。也可手动验证命令接口。

```bash
printf '%s\n' '{"session_id":"example","hook_event_name":"UserPromptSubmit","prompt":"concise answers"}' |
  rsimem-claude-hook --db /absolute/path/memory.sqlite3
```

命中时标准输出为包含 `hookSpecificOutput.hookEventName` 和 `additionalContext` 的 JSON。钩子发生错误时退出码为 1，标准错误只包含错误类型。Claude Code 对命令钩子失败的处理由其自身配置决定。

## 能力边界

当前接入读取本地语义记忆并输出上下文，记忆由 `rsimem-memory` 或 `MemoryRuntime` 的写入接口管理。Claude Code 的提示词用于检索，钩子本身不会把提示词或会话记录写入记忆数据库。注入文本会按 Claude Code 的机制进入会话和会话记录。

项目的 `MemoryRuntime` 可在有观察器时记录检索以及向钩子响应输出的记忆，默认钩子入口没有持久化事件观察器。Claude Code 的钩子协议不提供宿主实际接收上下文的确认回执。当前没有自动提取会话记忆、任务成功反馈、会话重启控制或完整上下文快照。

官方协议见 [Claude Code hooks reference](https://code.claude.com/docs/en/hooks)。
