# 错误码语义（全站统一）

所有工具返回统一 envelope：

```json
{"ok": true,  "data": {...}}
{"ok": false, "error": {"code": "INVALID_INPUT", "message": "...", "retryable": false}}
```

| code | 含义 | retryable | 模型应做什么 |
|---|---|---|---|
| `INVALID_INPUT` | 参数非法、格式错、取值越界、正则/表达式/URL 解析失败 | false | 改参数后重试；**不要**原样重试 |
| `UNSUPPORTED` | 该模式、单位、域名、算法不被支持 | false | 换工具或换策略（如改用 `text_truncate`） |
| `NOT_FOUND` | 目标不存在（文件、目录、域名、列、路径） | false | 先用 `file_list` / `data_csv_preview` 确认存在再调用 |
| `TOO_LARGE` | 超过字符数、行数、条数上限 | false | 先用 `text_split` / `data_table_ops` 缩减输入 |
| `INTERNAL` | 服务端或网络异常（超时、连接失败、IO 错误） | true | 原样重试不超过 2 次，仍失败则向用户报告 |

## 约定

- `retryable=true` 只出现在 `INTERNAL` 与网络类错误上；其余一律 `false`。
- 每个工具描述的「【输出结构】」段都列出了该工具可能返回的 `error.code` 及其含义，模型据此决策。
- 「校验不通过」属于**业务结论**而非错误：例如 `json_schema_validate` 返回 `ok=true, data.valid=false`。
- HTTP 状态码不是 MCP 错误：`http_request` / `fetch_url` 对非 2xx 仍返回 `ok=true`，请读 `status` / `status_code` 与 `ok_status`。
