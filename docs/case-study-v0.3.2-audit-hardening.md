# Case Study: M1–M3 审计推动 v0.3.2

2026-07-23，我们用 AI Code Factory 对 AI-Worker-Platform 的 M1、M2、M3
进行三员工并行审计。代码审计成功完成，但运行过程暴露出代码工厂自身的五个问题：

1. 后台命令退出后，普通子进程会被执行环境回收。
2. Tk 单实例收到 `show` 后没有真正置前窗口。
3. GUI 服务重启时可能与旧 socket 发生短暂交接竞态。
4. 员工可能写出字段齐全但类型错误的 `RESULT.json`。
5. `.ai-code-factory/` 会出现在目标项目的 Git 状态中。

v0.3.2 将这些实战问题转化为可复用能力：

- 本地员工默认使用 systemd transient unit，脱离主控进程继续运行；
- `show` 通过 Tk 主线程队列执行窗口恢复与聚焦；
- 单实例协议增加确认响应、`ping` 和短交接重试；
- 新增 `aicf monitor --terminal`，直接打开 Ptyxis、GNOME Terminal 或系统终端；
- `status`、`collect`、`integrate` 严格验证 Result v2；
- `prepare/run` 自动写入仓库本地 `.git/info/exclude`。

验证包括 120 项自动测试、Skill 结构校验、发行包构建，以及真实 systemd
worker 冒烟：启动父进程退出后，worker 仍完成运行并写出完整日志。

这次迭代说明，代码工厂的可靠性应来自真实工作负载，而不是只在单元测试中模拟多员工。
