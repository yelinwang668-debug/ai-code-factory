# AI Code Factory

一个遵循“效率第一、能跑就交付”的 Codex Skill：把明确的代码方案拆成多个独立任务，让 Codex CLI、Claude Code 或其他 CLI Agent 在本地或 SSH 工作机上并行写代码，再由主控合并、运行和提交。

它不是新的 Agent 框架，也不是审计平台。第一版只解决最有价值的事情：

1. 按代码边界拆任务。
2. 为员工创建隔离 Git worktree。
3. 用统一 `TASK.md` 下发工作。
4. 用统一 `RESULT.json` 收集提交。
5. 主控合并后做最小运行验证。

## 适用场景

- 一台主力电脑规划，多台常开电脑通过 SSH 执行。
- 同一台机器并行启动多个 Codex CLI。
- 混用 Codex、Claude Code、DeepSeek 或未来的 CLI Agent。
- 不想先搭复杂 Orchestrator，只想马上提高代码产出速度。

## 安装

```bash
git clone https://github.com/yelinwang668-debug/ai-code-factory.git
mkdir -p ~/.codex/skills
ln -s "$(pwd)/ai-code-factory/skill/ai-code-factory" ~/.codex/skills/ai-code-factory
```

重新启动 Codex 后，可直接说：

```text
使用 $ai-code-factory 阅读这个项目方案，建议如何拆分，等我确认员工数量后开始并行开发。
```

## 工作方式

```text
讨论并确认方案
      ↓
按代码边界拆分任务
      ↓
用户确认员工数与模型
      ↓
创建 worktree + TASK.md
      ↓
并行启动 CLI Agent
      ↓
收集 RESULT.json + Git commit
      ↓
主控 cherry-pick
      ↓
启动/测试通过后提交
```

详细行为定义在 [SKILL.md](skill/ai-code-factory/SKILL.md)。

## 手动使用协调脚本

仅依赖 Python 3 和 Git。先创建 `tasks.json`：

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

准备任务：

```bash
python3 skill/ai-code-factory/scripts/factory.py prepare \
  --repo /path/to/project \
  --tasks /path/to/tasks.json
```

查询和汇总：

```bash
python3 skill/ai-code-factory/scripts/factory.py status --run-dir <run-dir>
python3 skill/ai-code-factory/scripts/factory.py collect --run-dir <run-dir>
```

## 模型与密钥

仓库不保存账号密码或 API Key。

- Codex / Claude Code：优先使用 CLI 已有登录状态。
- API 模型：使用环境变量，例如 `DEEPSEEK_API_KEY`。
- SSH：使用 SSH key，不把密码写进任务文档。

模型只是可替换员工，`TASK.md`、Git commit 和 `RESULT.json` 才是稳定协议。

## 当前范围

已支持任务准备、worktree 隔离、状态查看和结果汇总。员工进程的长期守护、额度调度、自动冲突解决和 Web 控制台不属于第一版；需要时再按真实瓶颈增加。

## 许可证

[Apache License 2.0](LICENSE)
