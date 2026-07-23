# AI Code Factory 后续演进方案

> 状态：本机规划文档，暂不作为当前版本能力承诺。
>
> 记录日期：2026-07-23

## 1. 产品定位

AI Code Factory 不应只是一个 Codex Skill。

最终定位：

> 一个可由人类、Codex、Claude Code 或其他主控调用的多模型代码生产工具。它把已经确认的开发方案拆成并行代码任务，在本地或 SSH 工作机上启动多个 AI 员工，收集提交，完成集成和最小运行验证。

Codex Skill、Claude Code Command 等只是入口适配器，核心能力必须独立运行。

## 2. 当前 v0.1

已经具备：

- Codex Skill 工作流程。
- `TASK.md` 任务协议。
- `RESULT.json` 结果协议。
- Git branch/worktree 隔离。
- `prepare`、`status`、`collect` Python 命令。
- Codex CLI、Claude Code、API 模型和 SSH 的概念说明。

当前限制：

- 只有 Codex 能直接安装并触发 Skill。
- 尚未真正自动启动或回收 AI 员工。
- Claude Code、DeepSeek 等还没有可运行 Adapter。
- 没有统一 Worker/Model/Host 配置。
- 没有 PID、日志、并发控制和重启恢复。
- 没有自动集成提交和运行验证。

因此 v0.1 是任务协议与 worktree 流程原型，不是完整编排产品。

## 3. 目标架构

```text
Human / Codex / Claude Code / Other Master
                       |
                  Adapter Layer
      ┌────────────────┼────────────────┐
      │                │                │
 Codex Skill    Claude Command      Direct CLI
      └────────────────┼────────────────┘
                       |
                AI Code Factory Core
      ┌────────────────┼────────────────┐
      │                │                │
 Task Planner    Worker Manager    Git Integrator
      │                │                │
 Task Files      Runtime Adapter    Build/Smoke Test
                       |
        ┌──────────────┼───────────────┐
        │              │               │
     Codex         Claude Code     Generic Command
        │              │               │
     Local         Local/SSH       API/Local Model
```

核心层不依赖特定模型厂商。

## 4. 稳定协议

需要长期保持稳定的只有：

- `factory.yaml`：机器、Runtime、模型和并发配置。
- `tasks.json`：主控拆出的代码任务。
- `TASK.md`：每名员工收到的完整工作指令。
- `RESULT.json`：状态、候选提交、验证结果和阻塞原因。
- Git commit：代码交付单元。
- 日志目录：保留员工标准输出和错误输出。

模型、CLI 和主控均可替换。

凭据规则：

- 配置只保存环境变量名或 Secret 引用。
- 不保存 API Key、密码和 SSH 私钥。
- Codex/Claude 优先复用 CLI 已有登录状态。
- SSH 使用 Key 和 host alias。

## 5. 目标 CLI

```bash
aicf init
aicf doctor
aicf plan plan.md
aicf prepare
aicf start
aicf status
aicf logs <worker>
aicf collect
aicf integrate
aicf verify
```

第一阶段不做 Web 控制台。CLI 能跑通后再判断是否需要图形界面。

## 6. 配置草案

```yaml
project:
  repo: /absolute/path/to/project
  verify:
    - pytest -q

execution:
  max_concurrency: 4
  logs_dir: ~/.local/state/ai-code-factory/logs

workers:
  - name: codex-local
    runtime: codex
    host: local
    model: gpt-5

  - name: claude-worker
    runtime: claude-code
    host: ubuntu-worker
    model: claude-sonnet

  - name: deepseek-worker
    runtime: openai-compatible
    host: local
    model: deepseek-coder
    base_url_env: DEEPSEEK_BASE_URL
    api_key_env: DEEPSEEK_API_KEY
```

实际字段必须在实现 Adapter 时根据各 CLI 的真实接口确认，不能直接把此草案当成冻结规范。

## 7. v0.2 最小范围

v0.2 只实现能够形成完整闭环的功能：

1. 独立 `aicf` CLI。
2. `aicf doctor` 环境检查。
3. `factory.yaml` 配置加载与校验。
4. Codex Runtime Adapter。
5. Claude Code Runtime Adapter。
6. Generic Command Adapter。
7. Local Executor。
8. SSH Executor。
9. 并发启动、PID 和日志记录。
10. `status`、`collect` 和重启后状态恢复。
11. 候选提交集成。
12. 项目已有构建命令或 smoke test 验证。
13. Codex Skill 改为调用核心 CLI。
14. Claude Code 对应的命令入口与安装说明。

## 8. 暂不实现

以下能力等待真实使用证明有必要后再做：

- Web 控制台。
- 数据库和消息队列。
- LangGraph、Temporal 等工作流引擎。
- 自动解决 Git 冲突。
- 自动购买、分配或轮换模型账号。
- 企业审批和复杂审计。
- Kubernetes 集群。
- 自主无限循环开发。

## 9. 推荐实施顺序

### 阶段 A：独立核心

- 将 `factory.py` 重构为可安装 Python 包。
- 增加 `aicf` 命令入口。
- 冻结 Task/Result schema。
- 实现配置解析和 `doctor`。

完成标准：人类不使用 Codex Skill，也能手动执行完整 CLI 流程。

### 阶段 B：真实员工启动

- Codex Adapter。
- Claude Code Adapter。
- Generic Command Adapter。
- Local/SSH Executor。
- PID、日志、并发和恢复。

完成标准：至少两种 Runtime 可以同时完成两个独立代码任务。

### 阶段 C：交付闭环

- 收集提交。
- 集成分支和 cherry-pick。
- 构建与 smoke test。
- 失败任务重派。

完成标准：从任务拆分到最终可运行提交无需人工复制上下文。

### 阶段 D：多入口

- 精简 Codex Skill，让它只负责规划和调用 `aicf`。
- 增加 Claude Code Command。
- 完善直接 CLI 文档。

完成标准：使用不同主控入口时，底层执行结果一致。

## 10. 成功标准

不以代码量或功能数量衡量，而以实际效率衡量：

- 10 分钟内完成新项目注册和环境检查。
- 多名员工不会同时修改同一个工作目录。
- 主控无需读取员工完整聊天记录。
- 主机重启后能够判断哪些任务已经完成。
- 更换模型不需要改变任务协议。
- 两个可并行任务的总交付时间明显低于串行执行。
- 最终代码可以构建或运行，并通过与改动相关的最小测试。

## 11. 下次继续时的第一步

不要先写更多宣传文档，也不要搭建 Web 平台。

下一次开发从以下任务开始：

> 把现有 `factory.py` 迁移成独立可安装的 `aicf` Python CLI，加入 `factory.yaml` 与 `aicf doctor`，保持现有 `prepare/status/collect` 行为兼容。

完成后再实现第一个真实 Codex Runtime Adapter。
