# CustomMCP

通用 MCP 服务器（资源型）：公司内部使用者（人）通过自己的 agent 统一消费两类可复用资产——**通用工具函数（tools）**与**多场景提示词模板（prompts）**。与业务无关、多 agent 复用，接入只需「连接地址 + 访问令牌」。

- 协议：MCP 2026-07-28 修订版（无状态），SDK `mcp` 2.x
- 规模：**26 个工具 · 19 条提示词 · 45 条单测**

## 功能介绍

### 工具（8 个域）

| 域 | 工具 | 说明 |
|---|---|---|
| 文本 | `text_truncate` / `text_split` / `text_normalize` / `text_diff` / `text_count` | 截断、切块（长度/段落/正则）、全半角与空白规范化、unified diff、字符/词/CJK 统计 |
| 时间 | `time_now` / `time_convert` / `time_format` / `time_add_days` | IANA 时区换算、时间戳格式化、日期推算 |
| 编码 | `codec_convert` / `hash_compute` / `json_schema_validate` | base64/hex/url/punycode、md5~blake2b 摘要、JSON Schema 校验 |
| 数据格式 | `data_csv_preview` / `data_format_convert` / `markdown_table_render` | CSV 结构探测与类型推断、JSON↔YAML↔CSV 互转、JSON→Markdown 表格 |
| 计算 | `calc_eval` / `unit_convert` | AST 白名单安全求值（非 eval）、长度/重量/存储/温度换算 |
| 网络 | `fetch_url` / `dns_lookup` | 仅 GET 正文抽取（体积/超时上限，可配出站白名单）、DNS 解析 |
| 文件（沙箱） | `file_read` / `file_write` / `file_list` | 仅沙箱根目录内读写，防路径遍历；未配置沙箱则不可用 |
| 代码辅助 | `regex_test` / `cron_parse` / `uuid_generate` / `lorem_generate` | 正则在线测试（分组+高亮）、cron 触发时间推算、UUID、占位文本 |

所有工具统一 `{ok, data|error}` envelope，只读幂等为主，输入/输出均有上限防撑爆上下文。

### 提示词（6 个场景域，命名空间版本化如 `domain/name/v1`）

| 域 | 模板 |
|---|---|
| 写作 `writing/*` | 三点式总结、文案润色、通知起草 |
| 翻译 `translate/*` | 英译中、中译英、术语表对齐翻译 |
| 工程 `engineering/*` | 代码评审 checklist、commit message、bug 报告结构化 |
| 计划分析 `planning/*` | WBS 任务拆解、会议纪要、调研报告框架、ADR |
| 面试求职 `interview/*` | 简历 bullet 打磨、90 秒自我介绍、模拟面试追问 |
| 运营客服 `support/*` | 工单分类、回复话术、FAQ 提炼 |

提示词模板以 YAML 资产管理，加载时自动校验（命名规范、参数声明、模板变量一致性）。

## 使用说明

### 本地运行

要求：Python ≥ 3.13，[uv](https://docs.astral.sh/uv/) 包管理。

```bash
uv sync --extra dev          # 安装依赖（dev 组含 pytest / openai）

uv run pytest -q             # 跑单测（45 例）

# 启动服务（Streamable HTTP，无状态，生产形态）
uv run python -m custommcp.server --transport streamable-http --host 0.0.0.0 --port 8607

# 本地调试用 stdio
uv run python -m custommcp.server
```

### 配置（环境变量）

| 变量 | 作用 | 默认 |
|---|---|---|
| `CUSTOMMCP_API_TOKEN` | 访问令牌，可多枚逗号分隔；不配置则不鉴权（仅限本地调试） | 无（不鉴权） |
| `CUSTOMMCP_FS_ROOT` | 文件工具沙箱根目录；不配置则文件工具整体不可用 | 无 |
| `CUSTOMMCP_FETCH_ALLOWLIST` | 网页抓取出站域名白名单（逗号分隔）；不配置则不限制 | 无 |

CLI 参数：`--transport {stdio,streamable-http}` `--host` `--port` `--path` `--api-token` `--log-level`。

### 使用者接入（无多租户）

只需两样：**连接地址 + 访问令牌**。不设使用者身份、不做工具面过滤与配额，持有效令牌即可使用全部能力，无/错令牌一律 401。令牌由服务方统一签发/轮换，只存环境变量，不进代码库。

在任意支持远程 MCP 的 agent 中登记：

```json
{
  "mcpServers": {
    "custommcp": {
      "type": "http",
      "url": "http://<服务器>:8607/mcp",
      "headers": { "Authorization": "Bearer <令牌>" }
    }
  }
}
```

### Docker 部署（已实测）

```bash
# 方式一：compose（推荐，含沙箱卷与健康检查）
CUSTOMMCP_API_TOKEN=<token> docker compose up -d --build

# 方式二：纯 docker
docker build -t custommcp:0.1.0 .
docker run -d --name custommcp -p 8607:8607 \
  -e CUSTOMMCP_API_TOKEN=<token> \
  -e CUSTOMMCP_FS_ROOT=/srv/custommcp-fs \
  -v custommcp-fs:/srv/custommcp-fs \
  custommcp:0.1.0

# 验证（应返回工具列表）
curl -X POST http://127.0.0.1:8607/mcp \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```

镜像要点：两阶段构建（运行阶段精简）、非 root 用户运行、健康检查（状态 `healthy`）、文件沙箱挂命名卷持久化（重建容器数据不丢）。

### 测试 agent

自带一个验证用测试 agent，用大模型 function calling 驱动工具（用于联调服务，非生产组件）：

```bash
uv run python scripts/test_agent.py --query "现在是纽约几点？把 hello 转成 base64"
uv run python scripts/test_agent.py --provider kimi --query "..."      # 换厂商
CUSTOMMCP_API_TOKEN=<token> uv run python scripts/test_agent.py --api-token <token> --query "..."  # 带令牌
uv run python scripts/test_agent.py                                     # 交互模式
```

大模型 key 运行时从 `--config` 指定文件读取（格式「厂商名：换行 token」），**不入库**。支持厂商：`minimax`（MiniMax-M3.1-Flash-Preview）、`kimi`（kimi-for-coding）。
