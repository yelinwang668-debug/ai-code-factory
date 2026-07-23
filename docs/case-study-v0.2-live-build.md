# 用 AI Code Factory 开发 AI Code Factory v0.2

> 本文记录一次真实 dogfooding：使用 v0.1 的任务协议和 worktree 流程，并行开发 v0.2 的独立 CLI、Runtime Adapter、进程 Supervisor 与可视化界面。

## 起点

- 日期：2026-07-23
- 基线提交：`9d340a7`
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

后续在这里记录实际运行命令、时间线、测试结果、失败与修复。只记录可复现事实，不复制员工的完整上下文。
