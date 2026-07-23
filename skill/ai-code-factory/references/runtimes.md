# Runtime adapters

运行前必须用本机 `--help` 确认参数，不假设不同版本接口一致。

## Codex CLI

典型非交互模式：

```bash
codex exec -C <worktree> "请完整读取并执行任务文档：<task-file>"
```

若希望保留终端供人工观察，可在对应 worktree 内启动交互式 `codex`，再发送同一句指令。

## Claude Code

先执行 `claude --help`，确认当前版本的非交互参数。工作目录必须是任务 worktree，提示词仍只引用 `TASK.md`。

## OpenAI-compatible / DeepSeek

优先使用已有的 CLI 或轻量适配器。密钥从环境变量读取，例如 `DEEPSEEK_API_KEY`；任务文件只记录环境变量名，不写值。

## SSH worker

主控可以用 SSH 在远端启动员工：

```bash
ssh <host> 'cd <worktree> && <runtime command>'
```

首次部署前人工确认 SSH host key、远端仓库路径和 runtime 登录状态。不要把 SSH 密码写入命令或配置；使用 SSH key。
