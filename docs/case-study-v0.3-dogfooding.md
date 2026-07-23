# 使用 AI Code Factory v0.2 开发 v0.3

这次升级不是模拟流程。主控使用 v0.2 为自身创建四个 Git worktree 和四份
`TASK.md`，并同时启动四个 Codex CLI 员工：

| 任务 | 产出 | 员工测试 |
|---|---|---:|
| planning | Plan v1、Task v2、依赖和写集校验 | 13 passed |
| transformers | Codex、Claude、Generic Prompt Transformer | 14 passed |
| recovery | Run State、恢复判定、能力匹配 | 7 passed |
| cli-integration | `plan`、`run`、`resume` | 14 passed |

公共契约先由主控冻结在 `docs/v0.3-contracts.md`。四个候选从同一提交
`db486cd` 开始，最终由主控生成并集成：

- `6363fda` Planner
- `0f780a8` Transformer
- `f3c87c1` Recovery/Assignment
- `bb728c2` CLI Integration

四个候选没有代码冲突。集成后的第一轮全量测试为：

```text
79 passed
```

主控随后补齐依赖就绪调度、Runtime Prompt 实际接入、版本和 Skill 文档，
最终发布候选验证为：

```text
81 passed
Skill is valid!
ai_code_factory-0.3.0 wheel and sdist built
```

## v0.2 真正有效的部分

- 能把方案按代码边界拆成独立任务。
- 能自动创建分支、worktree、`TASK.md`、结果目录和 manifest。
- 员工只读自己的任务文档，不需要复制主控的长对话。
- `RESULT.json` 足以让主控快速判断实现、测试和风险。
- `collect` 和 `integrate` 可以直接收集并合并四个候选。

## 实战暴露的问题

1. 四个独立 `aicf start` 同时写 `workers.json` 时会发生状态覆盖。
2. 在受控嵌套执行环境中，短命启动进程退出后，长命子进程可能被回收。
3. 员工可以修改 worktree，但 Git worktree metadata 可能仍是只读；代码完成后
   无法自行 commit，需要主控代为生成 candidate。
4. Dashboard 只监听 Worker 本机地址时，Windows 主控看不到；必须明确提供 SSH
   端口转发和访问地址。
5. `blocked` 同时表示实现受阻和交付权限受阻，状态语义仍需继续细分。

这些问题没有被隐藏。v0.3 增加持久化 Run State 和恢复判定，但跨进程状态锁、
远程会话级监控和一键建立可视化通道仍是后续版本的明确工作。

## 结论

v0.2 已经能提高并行代码产出效率：四个模块同时实现，主控只承担公共契约、
候选提交、集成和全量测试。它还不是完整的远程代码车间，尤其是守护和可视化
仍受运行环境影响。此次 dogfooding 为下一步改进提供了可复现证据，而不是假设。
