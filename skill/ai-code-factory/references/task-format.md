# Task format

`tasks.json` 是对象数组：

```json
[
  {
    "id": "api",
    "title": "实现 HTTP API",
    "instructions": "复用现有 service 层，实现用户方案中列出的端点。",
    "write_paths": ["src/api/", "tests/api/"],
    "verify": ["pytest -q tests/api"]
  }
]
```

字段规则：

- `id` 只能包含字母、数字、点、下划线和短横线，并且在一次 run 内唯一。
- `title`、`instructions` 必填。
- `write_paths` 和 `verify` 可为空数组。
- 命令只是员工参考，不由准备脚本自动执行。

员工必须将 `RESULT.json` 写到任务文档指定的绝对路径：

```json
{
  "status": "completed",
  "candidate_commit": "完整 Git SHA",
  "summary": "实现了什么",
  "verification": [
    {"command": "pytest -q tests/api", "result": "passed"}
  ],
  "risks": []
}
```

`status` 使用 `completed` 或 `blocked`。被阻塞时 `candidate_commit` 可为空，并在 `risks` 中写明阻塞原因。
