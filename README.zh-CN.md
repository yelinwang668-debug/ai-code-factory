# AI Code Factory

> 把一份代码方案变成多个 AI 员工的并行产出——无需先搭建复杂的 Agent 平台。

中文 · [English](README.md)

AI Code Factory 是一个轻量级 Codex Skill。它把已经确认的开发方案拆成相互独立的代码任务，为每个 AI 员工创建隔离的 Git worktree，并通过简单的文件协议收集代码提交。

你可以使用 Codex CLI、Claude Code、DeepSeek 工具或未来出现的任何 CLI Agent。模型可以随时替换，工作流程保持不变。

## 为什么需要它？

同时让五个 AI 修改同一个目录，结果通常是代码冲突；让四个 AI 围着一个开发者做审计，增加的是流程，不是产出。

AI Code Factory 采用更实用的方式：

- 按代码边界拆分工作，而不是设置形式化角色。
- 每名员工使用独立分支和 Git worktree。
- 用 `TASK.md` 下发聚焦的代码任务。
- 用 `RESULT.json` 和 Git commit 返回精简结果。
- 最后由一个主控完成合并、运行和交付。

没有编排服务器和数据库。只需要 Python 3、Git、你已经在使用的 AI CLI，以及一个可选的只读 Dashboard。

## 适合谁？

- 希望多个 AI Agent 同时编写代码的个人开发者。
- 使用 Windows/macOS 主力机，通过 SSH 控制常开 Linux 工作机的用户。
- 希望混用 Codex CLI、Claude Code、API 模型或本地模型的团队。
- 重视“可以运行、快速迭代”，不想被复杂流程拖慢的创造者。

## 工作流程

```text
讨论并确认方案
      ↓
按代码边界拆分独立任务
      ↓
确认员工数量与模型
      ↓
创建 worktree + TASK.md
      ↓
并行启动 CLI Agent
      ↓
收集 RESULT.json + Git commit
      ↓
主控 cherry-pick 并处理集成问题
      ↓
构建 / 冒烟测试 / 提交 / 交付
```

## 安装

```bash
git clone https://github.com/yelinwang668-debug/ai-code-factory.git
cd ai-code-factory
python3 -m pip install .
mkdir -p ~/.codex/skills
ln -s "$(pwd)/skill/ai-code-factory" \
  ~/.codex/skills/ai-code-factory
```

重启 Codex，然后输入：

```text
使用 $ai-code-factory 阅读这个实现方案，提出可以并行开发的任务拆分，
等我确认员工数量后开始编写代码。
```

## 包含什么？

- 定义主控与 AI 员工协作方式的 Codex Skill。
- 自动创建 Git worktree 和任务分支。
- 稳定的 `TASK.md` 与 `RESULT.json` 协议。
- Codex CLI、Claude Code、API 模型及 SSH Worker 使用说明。
- 仅依赖 Python 标准库的 `aicf` CLI，支持任务准备、进程守护、日志、恢复、集成和验证。
- `aicf watch` 终端面板、原生桌面监控窗口和只读 Web Dashboard。

## v0.4.1 快速使用

```bash
# 小任务：生成单员工计划
aicf plan --fast --request "修复登录按钮颜色"

# 可并行需求：验证 Task v2、保存计划并启动
aicf plan --parallel --request "实现用户登录" \
  --tasks tasks.json --output user-login.plan.json
aicf run user-login.plan.json --config factory.yaml

# 自动推进依赖、有限重试并等待全部员工结束
aicf wait --run-dir .ai-code-factory/runs/user-login \
  --config factory.yaml

# 在隔离 delivery 分支集成并运行 project.verify
aicf deliver --run-dir .ai-code-factory/runs/user-login \
  --config factory.yaml

# 确认结果后，将已验证 delivery 快进当前干净项目
aicf deliver --run-dir .ai-code-factory/runs/user-login \
  --config factory.yaml --apply

# Ubuntu 桌面直接打开可见终端进度窗口（无需浏览器）
aicf monitor --run-dir .ai-code-factory/runs/user-login --terminal
# 可选 Tk 原生窗口
aicf monitor --run-dir .ai-code-factory/runs/user-login
# 后台启动；再次执行会唤醒现有单实例
aicf monitor --run-dir .ai-code-factory/runs/user-login --detach
```

## Windows 主控 → Linux 代码车间

仓库、plan、`factory.yaml`、AI CLI 登录状态和环境变量保留在常开的 Linux Worker。
Windows 配置普通 OpenSSH host alias 后，一条命令完成
`doctor → run → wait → deliver`：

```powershell
aicf remote ubuntu-worker --repo /srv/projects/my-app flow `
  --plan plans/release.plan.json
```

plan 参数是 Linux 上已经上传或已存在的路径。若非交互 SSH 的 `PATH` 找不到
`aicf`，增加 `--aicf /absolute/path/to/aicf`。状态、日志和各阶段也可以单独执行：

```powershell
aicf remote ubuntu-worker --repo /srv/projects/my-app doctor
aicf remote ubuntu-worker --repo /srv/projects/my-app status --run-dir /srv/projects/my-app/.ai-code-factory/runs/release
aicf remote ubuntu-worker --repo /srv/projects/my-app logs --run-dir /srv/projects/my-app/.ai-code-factory/runs/release --worker codex-local
aicf remote ubuntu-worker --repo /srv/projects/my-app wait --run-dir /srv/projects/my-app/.ai-code-factory/runs/release
aicf remote ubuntu-worker --repo /srv/projects/my-app deliver --run-dir /srv/projects/my-app/.ai-code-factory/runs/release
```

可直接复用 [`examples/windows-remote.ps1`](examples/windows-remote.ps1)。
Linux 端员工由 user systemd transient unit 托管，所以 SSH 断开不会终止员工。
Ubuntu 重启后，重新连接并依次执行 `remote resume`、`wait`、`deliver`；run state、
worktree、日志和提交仍保留在磁盘。整个流程只使用已配置的 SSH alias/key，不保存
密码或私钥。

## v0.2 兼容命令

创建 `tasks.json`：

```json
[
  {
    "id": "backend",
    "title": "实现后端接口",
    "instructions": "按已确认方案实现接口，复用现有 service。",
    "write_paths": ["src/api/", "tests/api/"],
    "verify": ["pytest -q tests/api"]
  }
]
```

准备隔离工作区：

```bash
python3 skill/ai-code-factory/scripts/factory.py prepare \
  --repo /path/to/project \
  --tasks /path/to/tasks.json
```

查看和汇总结果：

```bash
python3 skill/ai-code-factory/scripts/factory.py status --run-dir <run-dir>
python3 skill/ai-code-factory/scripts/factory.py collect --run-dir <run-dir>
```

完整工作规范见 [SKILL.md](skill/ai-code-factory/SKILL.md)。

## 守护和观察员工

```bash
aicf doctor --config factory.yaml
aicf start --run-dir <run-dir> --task backend \
  --worker codex-local --config factory.yaml
aicf workers --run-dir <run-dir>
aicf watch --run-dir <run-dir>
aicf logs --run-dir <run-dir> --worker codex-local
aicf dashboard --run-dir <run-dir>
```

优先使用系统终端中的可见实时面板：

```bash
aicf monitor --run-dir <run-dir> --terminal
```

需要 Tk 原生窗口时：

```bash
aicf monitor --run-dir <run-dir>
aicf monitor --repo /path/to/project
# 默认只读；确实需要停止、重试或恢复员工时才启用控制
aicf monitor --run-dir <run-dir> --control
```

本地 CLI 员工默认由 systemd transient unit 托管，主控命令退出后继续运行。
Result v2 会在 `status/collect/integrate` 时严格校验，运行目录通过本地 Git exclude
自动隐藏。若系统缺少 Tkinter，在 Ubuntu 安装 `python3-tk`。浏览器 Dashboard
继续保留，用于 Windows/macOS 通过 SSH 端口转发远程观察。

Dashboard 默认监听 `127.0.0.1:8787`。观察远程 Ubuntu Worker 时使用 SSH 端口转发：

```bash
ssh -L 8787:127.0.0.1:8787 ubuntu-worker
```

## 安全

AI Code Factory 不要求把凭据写入任务文件或仓库。请使用 CLI 已有登录状态、环境变量和 SSH Key。详情见 [SECURITY.md](SECURITY.md)。

## v0.4 安全交付闭环

- 员工少于任务数时自动排队，不再要求一次提供同等数量员工。
- 下游任务启动前自动取得已完成依赖的代码。
- `execution.max_attempts` 限制意外中断后的恢复次数。
- `aicf wait` 自动推进依赖并等待最终状态。
- `aicf deliver` 验证候选来源和实际写集，在隔离 worktree 集成。
- 项目验证失败或 cherry-pick 冲突时不修改主项目。
- `DELIVERY.json` 保存最终 commit、验证命令、集成分支和交付状态。

## 当前范围

v0.4.1 在 v0.4 交付闭环上增加简短的 Windows → Linux SSH 控制入口，并继续保留
持久员工、严格 Result、恢复与可视化能力，补齐从任务执行到
安全集成、运行验证和最终交付记录的闭环。它仍保持轻量，不包含额度调度、自动解决
语义冲突或密钥托管。

真实实战报告：[使用 AI Code Factory 开发 AI Code Factory](docs/case-study-v0.2-live-build.md)。

v0.3 实战报告：[使用 v0.2 开发 v0.3](docs/case-study-v0.3-dogfooding.md)。

v0.3.2 实战报告：[M1–M3 审计推动可靠性修复](docs/case-study-v0.3.2-audit-hardening.md)。

v0.4.1 实战报告：[三个真实项目补齐 Windows → Linux 远程闭环](docs/case-study-v0.4.1-windows-linux-remote.md)。

## 参与项目

欢迎提交 Issue、改进建议、Runtime 适配器和聚焦的 Pull Request。如果这个工作流帮助你更快交付代码，欢迎点一个 ⭐，让更多开发者看到它。

## 许可证

[Apache License 2.0](LICENSE)
