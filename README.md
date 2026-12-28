# CustomMCP

<!-- markdownlint-disable MD013 -->

面向多 Agent 复用的通用工具与提示词 MCP 服务器。

将通用能力沉淀为可复用资产，让 Agent 接入只需「连接地址 + 访问令牌」。

[![Python](https://img.shields.io/badge/Python-3.13%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![MCP](https://img.shields.io/badge/MCP-2026--07--28-6E56CF)](https://modelcontextprotocol.io/)
[![Tools](https://img.shields.io/badge/Tools-72-0EA5E9)](src/custommcp/tools)
[![Prompts](https://img.shields.io/badge/Prompts-47-8B5CF6)](src/custommcp/templates)
[![Tests](https://img.shields.io/badge/Tests-141%20passed-2EA043)](tests)
[![License](https://img.shields.io/badge/License-MIT-F59E0B)](LICENSE)

---

CustomMCP 将 **通用工具函数（Tools）** 与 **多场景提示词模板（Prompts）** 封装为统一的 MCP 服务，供公司内部不同 Agent 复用。服务与具体业务解耦，支持 stdio 与 Streamable HTTP，并提供令牌鉴权、文件沙箱和出站白名单。

## 目录

- [核心特性](#核心特性)
- [能力总览](#能力总览)
  - [工具](#工具)
  - [提示词](#提示词)
- [快速开始](#快速开始)
- [配置说明](#配置说明)
- [Agent 接入](#agent-接入)
- [Docker 部署](#docker-部署)
- [许可证](#许可证)

## 核心特性

| 多 Agent 复用 | 统一工具契约 | 安全边界 | 灵活部署 |
| :---: | :---: | :---: | :---: |
| 工具与提示词集中管理，与业务解耦 | 标准化描述、参数、返回值与错误结构 | 令牌鉴权、文件沙箱、出站白名单 | 支持 stdio、HTTP 与 Docker |

- **协议**：MCP 2026-07-28 修订版（无状态），SDK `mcp` 2.x
- **规模**：8 个工具域 / 72 个工具，12 个提示词场景域 / 47 条模板
- **质量**：141 条单元测试，包含工具契约门禁

## 能力总览

### 工具

每个工具都遵循统一契约：

- 描述采用「用途 / 何时使用 / 何时不用 / 输入口径 / 输出结构 / 限制 / 示例」7 段式。
- 参数在 `inputSchema` 中提供 `description`、`enum` 或取值边界。
- 返回统一 `{ok, data | error}` 结构，并发布 `outputSchema`。

#### 完整工具清单（8 个域 / 72 个工具）

| 域 | 工具 | 说明 |
| :--- | :--- | :--- |
| **文本（12）** | `text_truncate` / `text_split` / `text_normalize` / `text_diff` / `text_count` | 截断、切块（长度/段落/正则）、全半角与空白规范化、unified diff、字符/词/CJK 统计 |
| | `text_regex_replace` / `text_unique_sort` / `text_case_convert` / `text_wrap` | 正则替换（含分组引用）、去重与排序、snake/camel/kebab 风格互转、按宽度换行 |
| | `text_redact` / `text_similarity` / `text_markdown_lint` | 手机号/邮箱/身份证/银行卡/IP 脱敏、文本相似度、Markdown 结构体检 |
| **时间（9）** | `time_now` / `time_convert` / `time_format` / `time_add_days` | IANA 时区换算、时间戳格式化、自然日推算 |
| | `time_parse` / `time_business_days` / `time_duration` / `time_date_info` / `time_diff` | 多格式日期解析、工作日推算（可传节假日）、时长格式化、ISO 周数/季度/闰年、两时刻间隔 |
| **编码（8）** | `codec_convert` / `hash_compute` / `json_schema_validate` | base64、base64url、hex、url、punycode 转换，MD5～BLAKE2b 摘要，JSON Schema 校验 |
| | `codec_base32` / `codec_jwt_decode` / `codec_url_build` / `codec_url_parse` / `codec_unicode_escape` | Base32、JWT 解析与 HMAC 验签、URL 拼装与解析、Unicode 转义 |
| **数据（11）** | `data_csv_preview` / `data_format_convert` / `markdown_table_render` | CSV 结构探测与类型推断、JSON ↔ YAML ↔ CSV 互转、JSON → Markdown 表格 |
| | `data_json_query` / `data_json_diff` / `data_table_ops` / `data_flatten` | JSONPath-lite 查询、JSON 结构差异、CSV 筛选/排序/分组聚合/去重、嵌套拍平 |
| | `data_xml_parse` / `data_toml_parse` / `data_ini_parse` / `data_chart_spec` | XML/TOML/INI 解析、表格转图表规格（labels + series） |
| **计算（10）** | `calc_eval` / `unit_convert` | AST 白名单安全求值（非 `eval`）、长度/重量/存储/面积/体积/速度/温度换算 |
| | `calc_statistics` / `calc_percent_change` / `calc_number_format` / `calc_ratio` | 描述统计、百分比变化、千分位/百分比/货币格式化、比值 |
| | `calc_compound_interest` / `calc_weighted_average` / `calc_gcd_lcm` / `calc_round_to` | 复利、加权平均、最大公约数与最小公倍数、按步长取整 |
| **网络（5）** | `fetch_url` / `dns_lookup` | GET 正文抽取（体积/超时上限，可配出站白名单）、DNS 解析 |
| | `http_request` / `http_status_lookup` / `http_link_check` | 只读 GET/HEAD 请求、状态码释义与重试建议、批量链接可达性 |
| **文件（7）** | `file_read` / `file_write` / `file_append` / `file_list` | 沙箱内读写/追加/列目录，防路径遍历；未配置沙箱则不可用 |
| | `file_glob` / `file_search` / `file_stat` | 按模式找文件、按内容搜索（支持正则）、文件元信息与行数 |
| **代码（10）** | `regex_test` / `cron_parse` / `uuid_generate` / `lorem_generate` | 正则测试（分组、高亮、替换预览）、cron 触发时间推算、UUID、占位文本 |
| | `code_semver` / `code_stacktrace_parse` / `code_diff_stat` | 语义化版本比较（含 prerelease）、Python/Java/Go 堆栈解析、变更规模统计 |
| | `code_sql_format` / `code_json_format` / `code_toc` | SQL 关键字大写换行、JSON 格式化/压缩/键排序、Markdown 目录生成 |

### 提示词

模板采用命名空间版本化命名，例如 `domain/name/v1`。v2 Schema 固定包含四个要素：

| 要素 | 作用 |
| :--- | :--- |
| `role` | 角色设定 |
| `template` | 任务内容 |
| `output_contract` | 输出结构约束 |
| `do_not` | 禁止事项 |

渲染时自动拼接为完整提示词。模板以 YAML 资产管理，加载时自动校验命名规范、受控域、必填字段、参数与模板变量一致性以及模板长度上限。

| 场景域 | 内置模板 |
| :--- | :--- |
| **写作** `writing/*` | 三点式摘要、文案润色、通知起草、工作邮件、周报、PRD |
| **翻译** `translate/*` | 英译中、中译英、术语表对齐、代码注释、字幕 |
| **工程** `engineering/*` | 代码评审、commit message、bug 报告、测试用例设计、重构方案、发布说明 |
| **计划分析** `planning/*` | WBS 拆解、会议纪要、调研框架、ADR、风险评估、决策矩阵 |
| **面试求职** `interview/*` | 简历 bullet、90 秒自我介绍、模拟面试追问、JD 匹配分析 |
| **运营客服** `support/*` | 工单分类、回复话术、FAQ 提炼、投诉升级 |
| **数据分析** `data-analysis/*` | 指标口径定义、SQL 分析、图表解读、指标异动归因 |
| **运维** `ops/*` | 故障排查 runbook、上线检查单、故障复盘报告 |
| **销售** `sales/*` | 客户跟进摘要、报价说明、竞品对比 |
| **人力** `hr/*` | JD 撰写、绩效面谈反馈 |
| **法务风险** `legal-risk/*` | 合同要点抽取、合规自查 |
| **教育** `edu/*` | 课程大纲、练习题生成 |

## 快速开始

### 环境要求

- [Python](https://www.python.org/) **3.13+**
- [uv](https://docs.astral.sh/uv/) 包管理器

### 1. 安装依赖

```bash
uv sync --group dev
```

`dev` 依赖组包含 `pytest` 与 `openai`。

### 2. 运行测试

```bash
uv run pytest -q
```

测试套件包含 **141 条单元测试**及工具契约门禁。

### 3. 启动服务

#### Streamable HTTP（生产形态）

```bash
uv run python -m custommcp.server \
  --transport streamable-http \
  --host 0.0.0.0 \
  --port 8607
```

#### stdio（本地调试）

```bash
uv run python -m custommcp.server
```

## 配置说明

### 环境变量

| 变量 | 作用 | 未配置时的行为 |
| :--- | :--- | :--- |
| `CUSTOMMCP_API_TOKEN` | 访问令牌，支持以英文逗号配置多枚令牌 | 不鉴权，仅限本地调试 |
| `CUSTOMMCP_FS_ROOT` | 文件工具沙箱根目录 | 文件工具整体不可用 |
| `CUSTOMMCP_FETCH_ALLOWLIST` | 网页抓取出站域名白名单，以英文逗号分隔 | 不限制出站域名 |

### CLI 参数

```text
--transport {stdio,streamable-http}
--host <host>  --port <port>  --path <path>
--api-token <token>  --log-level <level>
```

> [!IMPORTANT]
> 请通过环境变量或安全的密钥管理方式提供访问令牌，不要将真实令牌提交到代码库。

## Agent 接入

接入只需两项信息：**连接地址 + 访问令牌**。项目不提供多租户身份、工具面过滤或配额能力；持有效令牌即可使用全部能力，无令牌或令牌错误均返回 `401`。

在任意支持远程 MCP 的 Agent 中添加以下配置：

```json
{
  "mcpServers": {
    "custommcp": {
      "type": "http",
      "url": "http://<服务器>:8607/mcp",
      "headers": {
        "Authorization": "Bearer <令牌>"
      }
    }
  }
}
```

> [!NOTE]
> 访问令牌由服务方统一签发和轮换，仅通过环境变量注入，不写入代码库。

## Docker 部署

### 方式一：Docker Compose（推荐）

包含文件沙箱卷与健康检查：

```bash
CUSTOMMCP_API_TOKEN=<token> docker compose up -d --build
```

### 方式二：Docker CLI

```bash
docker build -t custommcp:0.1.0 .

docker run -d \
  --name custommcp \
  -p 8607:8607 \
  -e CUSTOMMCP_API_TOKEN=<token> \
  -e CUSTOMMCP_FS_ROOT=/srv/custommcp-fs \
  -v custommcp-fs:/srv/custommcp-fs \
  custommcp:0.1.0
```

### 验证服务

以下请求应返回工具列表：

```bash
curl -X POST http://127.0.0.1:8607/mcp \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```

### 镜像特性

- 两阶段构建，运行阶段保持精简
- 使用非 root 用户运行
- 内置健康检查，正常状态为 `healthy`
- 文件沙箱挂载命名卷，容器重建后数据仍可保留

## 许可证

本项目基于 [MIT License](LICENSE) 开源。

---

CustomMCP · 让通用能力在每一个 Agent 中复用。
