# Task format

`tasks.json` 是 Task v2 对象数组。旧版最小字段仍兼容：

```json
[
  {
    "schema_version": 2,
    "id": "api",
    "title": "实现 HTTP API",
    "instructions": "复用现有 service 层，实现用户方案中列出的端点。",
    "context": ["docs/architecture.md"],
    "write_paths": ["src/api/", "tests/api/"],
    "read_only_paths": ["src/domain/"],
    "depends_on": [],
    "capabilities": ["python", "backend"],
    "acceptance": ["接口返回约定状态码"],
    "verify": ["pytest -q tests/api"]
  }
]
```

字段规则：

- `id` 只能包含字母、数字、点、下划线和短横线，并且在一次 run 内唯一。
- `title`、`instructions` 必填。
- `context`、`write_paths`、`read_only_paths`、`depends_on`、`capabilities`、
  `acceptance` 和 `verify` 可为空数组。
- 命令只是员工参考，不由准备脚本自动执行。

员工必须将 `RESULT.json` 写到任务文档指定的绝对路径：

```json
{
  "schema_version": 2,
  "task_id": "api",
  "status": "completed",
  "candidate_commit": "完整 Git SHA",
  "summary": "实现了什么",
  "changed_files": ["src/api/routes.py"],
  "verification": [
    {"command": "pytest -q tests/api", "exit_code": 0, "summary": "8 passed"}
  ],
  "risks": []
}
```

完成后运行 `aicf status --run-dir <run-dir>`。该命令严格校验 Result v2：
`schema_version` 必须是整数 `2`（不能是字符串 `"2"`）；字段不可缺失；
`completed` 必须提供非空 `candidate_commit`。无效结果显示为 `invalid`，
不会进入集成。

`status` 使用 `completed`、`failed` 或 `blocked`。被阻塞时
`candidate_commit` 可为空，并在 `risks` 中写明阻塞原因。
