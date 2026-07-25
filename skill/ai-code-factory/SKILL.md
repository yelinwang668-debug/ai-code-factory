---
name: ai-code-factory
description: 将已经讨论清楚的代码方案拆成可并行任务，创建隔离 Git worktree 与任务文档，调度 Codex CLI、Claude Code 或其他命令行 AI 员工，收集提交并以“能运行、无明显错误”为标准完成集成。适用于用户要求多 AI 并行开发、SSH 执行机、代码工厂、任务分发或提高代码产出效率时。
---

# AI Code Factory

把主控机当作“车间主管”，把本地或 SSH 主机上的 CLI Agent 当作“代码员工”。核心流程只有：拆分、并行编写、收集、集成、运行验证、提交。

## 工作原则

- 效率第一，采用能跑通的最小方案，不额外建立审批、审计或复杂编排层。
- 仅并行无强依赖、写集尽量不重叠的任务。存在前置依赖时先完成前置任务。
- 每名员工在独立 Git worktree 和分支工作，不让多个员工同时修改同一目录。
- 主控负责最终合并和运行验证；员工只提交自己负责的代码。
- 不要求用户在对话、任务文件或仓库中提供密码、API Key。只引用环境变量名或本机已有登录状态。
- 在启动可能产生模型费用的员工前，先向用户展示任务拆分、员工数和模型选择并取得确认。

## 1. 理解方案

先读取用户给出的方案和当前仓库。检查现有结构、`AGENTS.md`、构建命令、测试命令和 Git 状态。不要重新设计已明确的架构。

只在会改变实现方向时询问。其余细节采用最简单的合理默认值。

## 2. 选择模式并拆分任务

- 单一、小范围修改使用 `fast`，只分配一名员工。
- 两个以上独立代码边界使用 `parallel`。
- 启动前向用户展示模式、任务和员工数量并取得确认。

按可独立提交的代码边界拆分，而不是固定 Research、Reviewer 等角色。每项任务必须包含：

- `id`：短标识，例如 `api`、`storage`。
- `title`：交付目标。
- `instructions`：具体实现要求。
- `write_paths`：主要写入路径，任务之间尽量不重叠。
- `verify`：员工应执行的最小验证命令。

将任务保存为 JSON。格式见 [references/task-format.md](references/task-format.md)。

向用户给出简短分工并确认员工数量。默认员工数等于可独立任务数，上限取用户可用并发槽。

保存并校验计划：

```bash
aicf plan --fast --request "<request>"
aicf plan --parallel --request "<request>" \
  --tasks <tasks.json> --output <plan.json>
```

## 3. 准备并启动

优先从仓库根目录执行：

```bash
aicf run <plan.json> --config factory.yaml
```

命令会创建 worktree、任务文档和持久化 Run State，按 capability 匹配员工，并只启动依赖已满足的任务。把输出的 run 目录记下来。

需要手动控制旧流程时使用：

```bash
aicf prepare --repo "$PWD" --tasks /absolute/path/to/tasks.json
```

如果仓库存在未提交修改，不猜测归属。优先让用户先提交，或确保任务不会读取这些未提交修改。

### 手动启动员工

读取 [references/runtimes.md](references/runtimes.md)，先用 `<runtime> --help` 核实当前 CLI 参数。每名员工的唯一初始指令是：

```text
请完整读取并执行任务文档：<absolute-task-file>
```

配置 `factory.yaml` 后启动员工：

```bash
aicf doctor --config factory.yaml
aicf start --run-dir <run-dir> --task <task-id> \
  --worker <worker-name> --config factory.yaml
```

可并行启动，但不要超过用户确认的数量。SSH 模式下，先确认远端路径、Git 仓库和 CLI 均存在。

### Windows 主控一键控制常开 Linux

plan 和 `factory.yaml` 已上传或已存在于 Linux 仓库时，Windows 使用已配置的
OpenSSH host alias 直接执行完整闭环：

```powershell
aicf remote ubuntu-worker --repo /srv/projects/app flow `
  --plan plans/release.plan.json
```

该入口依次运行 `doctor`、`run`、`wait` 和 `deliver`。也可将 `flow` 换成
`doctor`、`run`、`status`、`logs`、`resume`、`wait` 或 `deliver` 单独控制。
非交互 SSH 找不到命令时使用 `--aicf /absolute/path/to/aicf`。参数由 argv 和
统一远端引用构造，不让用户拼长串 SSH 命令；只使用 SSH alias/key，不保存密码或私钥。

SSH 断开不会终止 systemd transient unit 中的员工。Ubuntu 重启后 unit 不会自动
回来，但 run state、worktree、日志和提交仍在；重新登录后执行 `remote resume`，
再执行 `wait` 和 `deliver`。恢复仍受 `execution.max_attempts` 限制。

要求员工完成后：

1. 运行任务文档中的验证命令。
2. 提交自己的代码。
3. 将结果按模板写到任务指定的 `RESULT.json`。
4. 执行 `aicf status --run-dir <run-dir>`，确认 Result v2 类型和必填字段有效。

## 4. 等待、恢复与收集

查看进程和实时终端面板：

```bash
aicf workers --run-dir <run-dir>
aicf watch --run-dir <run-dir>
```

Ubuntu 有图形桌面时优先打开真正可见的终端监控窗口：

```bash
aicf monitor --run-dir <run-dir> --terminal
```

需要原生 Tk 窗口时使用 `aicf monitor --run-dir <run-dir> --detach`。它默认
只读并保持单实例；再次执行会置前现有窗口。只有用户明确要求从窗口停止、
重试或恢复员工时才添加 `--control`。需要跨机器浏览器观察时再启动 Dashboard：

```bash
aicf dashboard --run-dir <run-dir>
```

员工完成后查看任务结果并汇总：

```bash
aicf status --run-dir <run-dir>
aicf collect --run-dir <run-dir>
```

进程或主机中断后执行：

```bash
aicf resume --run-dir <run-dir> --config factory.yaml
```

只恢复未完成且依赖已经完成的任务，不重复启动已有有效
`RESULT.json` 和 candidate commit 的任务。

需要让依赖任务自动接续并等待整个 Run 结束时使用：

```bash
aicf wait --run-dir <run-dir> --config factory.yaml
```

它会把已完成依赖合入下游员工的 worktree 后再启动任务。员工意外中断时只按
`execution.max_attempts` 有限重试，不无限循环。

本地 CLI 员工默认由 systemd transient unit 托管；主控命令退出后员工继续运行。
`prepare/run` 会把 `.ai-code-factory/` 加入仓库本地 `.git/info/exclude`，不修改
项目的 `.gitignore`。

不要为了“上下文完整”复制员工的全部对话。主控只读取 `TASK.md`、`RESULT.json`、提交 diff 和验证结果。

## 5. 集成与交付

员工全部完成后，优先使用安全交付命令：

```bash
aicf deliver --run-dir <run-dir> --config factory.yaml
```

它会检查候选 commit、实际写集和任务启动基线，在独立 delivery worktree 中按依赖顺序
集成，并执行 `project.verify`。成功后生成 `<run-dir>/DELIVERY.json`。确认需要把结果
快进当前项目且项目仍位于原始 base commit 时使用：

```bash
aicf deliver --run-dir <run-dir> --config factory.yaml --apply
```

发生冲突或验证失败时不会修改主项目 worktree。需要人工处理时保留 delivery worktree。
旧的 `integrate`、`verify` 命令继续兼容手动流程。

默认最小验证：

1. 构建或启动命令能成功。
2. 与改动直接相关的测试通过。
3. 运行一次核心路径或 smoke test。

验证通过后提交。向用户只报告：

- 哪些代码任务已完成。
- 最终提交。
- 如何运行及验证结果。
- 尚存的实际风险。

不要把格式偏好、非阻塞建议或额外审计当成交付阻碍。

## 故障处理

- 某员工失败：保留其他员工成果，只重派失败任务。
- 写集冲突：停止冲突任务之一，重新切小或改为串行。
- CLI/模型不可用：更换 runtime，不改变任务协议。
- 主机重启：worktree、任务文件和 Git 提交仍在；重新运行 `status` 后只启动未完成任务。
- 任务边界判断错误：主控调整 `TASK.md`，不要搭建新的调度平台来解决一次性问题。
