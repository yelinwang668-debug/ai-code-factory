# AI Code Factory 宣传文案 / Promotion Copy

以下文案可直接复制，也可以根据平台长度删减。

## GitHub 简短介绍

### 中文

把一份开发方案拆给多个 AI 员工并行实现：自动隔离 Git worktree，统一下发任务、收集提交，支持 Codex CLI、Claude Code 和 SSH Worker。

### English

Turn one coding plan into parallel AI work with isolated Git worktrees, simple task/result files, and support for Codex CLI, Claude Code, and SSH workers.

## 中文发布文案

我开源了 **AI Code Factory**。

它解决的不是“如何再造一个 Agent 框架”，而是一个更直接的问题：怎样让多个 AI 真正同时写代码，提高交付速度？

它会把已经确认的方案按代码边界拆开，为每个 AI 员工创建独立 Git worktree，通过 `TASK.md` 下发任务，再通过 `RESULT.json` 和 Git commit 收集结果。最后由主控合并、运行、提交。

支持 Codex CLI、Claude Code、DeepSeek/API 工具以及 SSH 常开工作机。只依赖 Python 3 和 Git，没有数据库、控制台和复杂 Orchestrator。

如果你也想把手里的 AI 从“聊天助手”变成“并行代码员工”，欢迎试用、提建议或点个 Star：

https://github.com/yelinwang668-debug/ai-code-factory

## English launch post

I open-sourced **AI Code Factory** — a lightweight Codex Skill for turning one implementation plan into parallel AI coding work.

Instead of building another agent framework, it focuses on the shortest path to more output:

- split work by code boundary;
- give every worker an isolated Git worktree;
- dispatch focused `TASK.md` files;
- collect `RESULT.json` plus Git commits;
- let one master integrate, run, and ship.

It works with Codex CLI, Claude Code, API-backed tools, and SSH workers. There is no orchestration server, database, or dashboard — just Python 3, Git, and the AI CLIs you already use.

If you want to turn AI assistants into a practical parallel coding team, try it, share feedback, or leave a star:

https://github.com/yelinwang668-debug/ai-code-factory

## 一句话口号 / Taglines

- 中文：少搭平台，多写代码。让多个 AI 员工真正并行交付。
- English: Less orchestration, more shipping. Put your AI coding workers in parallel.
