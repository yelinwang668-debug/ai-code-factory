# Case Study：三次真实项目补齐 Windows → Linux 远程闭环

本轮在三个真实项目中使用 Windows 主控和常开 Ubuntu Worker。任务本身都能完成，
但人工拼接 SSH 命令把相同的运行问题重复暴露出来：

1. 非交互 SSH 与 systemd user service 的 `PATH` 不同，CLI 在终端可用、员工进程中
   却找不到。修复策略是 supervisor 启动 transient unit 时显式传递当前 `PATH`；
   远程入口另提供 `--aicf /absolute/path/to/aicf`，避免依赖 shell profile。
2. 目标仓库本身可能是 linked worktree，`.git` 是文件而非目录。准备流程必须通过
   Git 解析 common dir，不能假定 `.git/` 可直接写入。
3. 员工曾生成字段看似齐全但类型错误的结果。`status`、恢复和 delivery 必须按
   Result v2 schema 校验，而不是只检查 `RESULT.json` 是否存在。
4. `project.verify` 中的命令依赖环境变量。配置只记录变量名，值留在 Ubuntu 已登录的
   user environment 或受控启动环境中；任务、日志和结果均不复制 secret。
5. 部分 CLI 员工写完 commit 和 `RESULT.json` 后仍不退出。恢复逻辑因此同时核对进程、
   Result schema 和 candidate commit；有效结果优先视为完成，异常进程则由有限重试
   处理，避免无限启动。

v0.4.1 把这些修复收敛成短命令：

```powershell
aicf remote ubuntu-worker --repo /srv/projects/app flow `
  --plan plans/release.plan.json
```

Windows 只启动本机 `ssh` argv；Linux 端参数由统一引用逻辑编码。`flow` 顺序执行
`doctor → run → wait → deliver`，而 `status`、`logs`、`resume`、`wait` 和 `deliver`
也可以单独调用。它使用已有 SSH alias 和 key，不保存密码或私钥。

员工由 Ubuntu 的 user systemd transient unit 托管，因此 Windows 关机、网络抖动或
SSH 断开不会终止已经启动的员工。Ubuntu 重启会终止 transient unit，但 run state、
worktree、日志和提交仍在磁盘；登录后执行 `aicf remote ... resume --run-dir ...`，
再执行 `wait` 和 `deliver` 即可。恢复次数仍受 `execution.max_attempts` 限制。

这次实践没有引入数据库、常驻 API 或 Web 控制面。远程层只是已有文件协议和 Linux
CLI 的安全薄封装，故障仍可通过普通 SSH、Git 和 JSON 直接排查。
