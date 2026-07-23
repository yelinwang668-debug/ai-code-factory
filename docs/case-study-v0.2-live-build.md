# 用 AI Code Factory 开发 AI Code Factory v0.2

> 本文记录一次真实 dogfooding：使用 v0.1 的任务协议和 worktree 流程，并行开发 v0.2 的独立 CLI、Runtime Adapter、进程 Supervisor 与可视化界面。

## 起点

- 日期：2026-07-23
- 规划提交：`9d340a7`
- 并行开发基线：`3d596db`
- 主控：Codex Desktop
- 执行员工：4 个 Codex CLI
- 目标：让 AI Code Factory 从 Codex Skill 原型变成可独立运行、可观察的多 AI 员工工具。

## 分工

| 员工 | 任务 | 独立写集 |
|---|---|---|
| 1 | CLI、配置、doctor 与现有命令兼容 | package CLI/config/doctor |
| 2 | Codex、Claude、Generic Runtime 与 Local/SSH Executor | runtimes/executors |
| 3 | Supervisor、PID、日志、并发、停止与恢复 | supervisor |
| 4 | 终端 watch 与轻量 Web Dashboard | ui/web |

## 实战日志

只记录可复现事实，不复制员工的完整上下文。

### 1. 准备

主控先提交公共 `WorkerSpec`、`TaskSpec`、`WorkerRecord` 与包骨架，再使用 v0.1 的 `factory.py prepare` 创建四个隔离 worktree：

```text
cli-core
runtimes
supervisor
visibility
```

四个任务绑定同一基线 `3d596db`，写集互不重叠。

### 2. 并行启动

主控同时启动四个 `codex exec`，模型均为 `gpt-5.6-sol`。任务只传入绝对 `TASK.md` 路径，员工在各自 worktree 工作。

### 3. 暴露的问题

本次 dogfooding 找到了三个 v0.1 缺口：

1. `TASK.md` 中使用了对员工无效的相对 reference 路径。
2. 员工沙箱可以修改 worktree，却不能写主仓库 `.git/worktrees/*`，因此无法创建 `index.lock` 和 candidate commit。
3. 新仓库没有声明 pytest 开发依赖；部分员工环境无法执行指定测试。

处理方式保持简单：

- 修正任务模板，使 Result 格式自包含。
- 员工完成代码与测试后，由主控复测并在对应分支提交。
- 在 `pyproject.toml` 增加 `dev` 测试依赖。

### 4. 员工成果

| 任务 | Candidate | 测试 |
|---|---|---|
| CLI/Core | `679e9a7` | 11 passed |
| Runtime/Executor | `f3a0ae0` | 12 passed |
| Supervisor | `85e7a1e` | 4 passed |
| Visibility | `3541277` | 7 passed |

Skill 的 `status` 和 `collect` 成功读取四份 `RESULT.json`，确认四项全部完成。

### 5. 集成

主控依次 cherry-pick 四个 candidate，没有发生代码冲突。随后补齐：

- `aicf start/workers/stop/logs/watch/dashboard`
- `aicf integrate/verify`
- Runtime、Supervisor 与 UI 的 CLI 连接
- 完整端到端测试

集成后全量结果：

```text
38 passed
```

### 6. 可视化验证

受执行平台限制，单次命令退出后其子进程会被回收。Supervisor 正确把这些进程标记为 `interrupted`，验证了恢复语义。

在同一持续进程内启动两名假员工后，终端面板显示：

```text
WORKER       STATUS   TASK  RUNTIME  PID     ELAPSED
employee-01  running  demo  generic  656739  0:00:00
employee-02  running  demo  generic  656740  0:00:00
```

Web Dashboard 与 JSON API 同时返回两名 `running` 员工，日志路径越界测试也通过。

### 7. 结论

v0.1 已经能够有效完成任务拆分、隔离并行和结果收集，但还不能自行解决员工 Git 权限与长期进程托管。

v0.2 将这些真实缺口变成产品能力：独立 CLI、Runtime Adapter、Supervisor、日志、恢复、终端面板和 Web Dashboard。整个版本由四名 AI 员工并行开发，主控负责公共接口、复测和集成。
