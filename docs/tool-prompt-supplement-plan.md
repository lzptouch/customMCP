# CustomMCP 工具 Prompt 补充：现状分析与实施计划

> 版本：v1（2026-12-27）  
> 范围：`src/custommcp/tools/**`（26 个工具）、`src/custommcp/prompts.py` + `src/custommcp/templates/*.yaml`（19 条提示词）、`src/custommcp/server.py`（注册层与 `instructions`）  
> 目标：让工具/提示词资产的「模型可读契约」足以覆盖绝大多数真实使用场景，模型选得对、填得准、错得了能自纠。

---

## 0. 摘要（先看结论）

现状代码质量不错（纯函数、幂等、有 envelope、有上限、有 45 条单测），但**作为 MCP 资产，它对模型「说什么」这件事投入太少**：

| 维度 | 现状实测 | 问题性质 |
|---|---|---|
| 工具描述 | 26 个工具描述平均 **120 字符**，最长 197 字符（`unit_convert`） | 描述只是「一句话功能 + Google 风格 Args 块」，没有适用场景、边界、示例、错误语义、组合建议 |
| 参数 schema | 26 个工具的参数 **0 条 description**（`inputSchema` 只有 type/default） | 模型只能靠名字猜参数含义、猜单位、猜枚举取值 |
| 枚举参数 | `mode` / `codec` / `algorithm` / `direction` / `from_format` / `to_format` / `flags` 全是自由 `string` | schema 层无 `enum`，模型必错一半，且服务端只能靠运行时报错纠正 |
| 输出契约 | 26 个工具 **全部 `outputSchema=False`**（返回注解为裸 `dict`） | 模型只能从 JSON 文本里猜字段结构，无法做 schema 校验与字段级引用 |
| 工具数量 | 26 | 缺 HTTP API 调用、JSONPath 查询、CSV 过滤聚合、日期解析、语义化版本比较、脱敏等高频场景 |
| 提示词 | 19 条，平均模板 134 字符，平均 1.6 个参数 | 缺角色设定、输出契约（要什么结构、什么粒度）、反例/禁止项、few-shot；域覆盖偏窄（无数据分析域、无销售/HR/法务/教育等） |
| 服务级引导 | `instructions` 仅两句 | 未告诉模型「这几十个工具该怎么选、怎么串、出错怎么办」 |

**三条主线**（对应下文 B1/B2/B3；已于 2026-12-27 全部落地，见 §17 执行记录）：

1. **描述工程化**：所有工具描述升级为统一的「7 段式契约」（用途/适用/不适用/输入口径/输出结构/限制/示例），参数描述从 docstring 迁移到 `inputSchema`（`Annotated[..., Field(description=...)]`，已实测可用），枚举改 `Literal[...]`，数值加 `ge/le`。
2. **输出契约化**：每个工具用 `TypedDict` 标注返回值 → SDK 自动发布 `outputSchema`（已实测 SDK 2.4.1 支持 TypedDict），模型可字段级校验。
3. **场景补齐**：工具 26 → **44**（新增 18 个，覆盖 API 调用、JSON 查询、表格运算、日期解析、版本比较、脱敏、diff/去重/命名风格等），提示词 19 → **45+**（扩到 12 个场景域）。

预估工作量：**12–16 人日**，分 6 个批次（见 §7），每批都有可验证的验收口径。

---

## 1. 范围界定：什么算「tool 工具 prompt」

本项目里，被模型看到的「prompt」分布在五个层次，必须一起补，否则只改一层收益有限：

| 层 | 载体 | 模型如何看到 | 现状 |
|---|---|---|---|
| L1 服务级引导 | `MCPServer(instructions=...)` | `initialize` 响应的 `instructions` 字段 | 2 句，弱 |
| L2 工具描述 | 工具函数 docstring → `Tool.description` | `tools/list` 的 `description` | 平均 120 字符，Google 风格 Args 块混在里面 |
| L3 参数契约 | 工具签名 → `Tool.inputSchema` | `tools/list` 的 `inputSchema` | 只有 type/default，**无 description、无 enum、无取值范围** |
| L4 输出契约 | 返回注解 → `Tool.outputSchema` | `tools/call` 的 `structuredContent` | **全部缺失**（裸 `dict` → SDK 判定 unstructured） |
| L5 提示词资产 | `templates/*.yaml` | `prompts/get` 返回文本 | 19 条，结构偏简 |

> 关键事实（已在本仓库实测确认，非推断）：
> - `mcp/server/mcpserver/tools/base.py` 中 `func_doc = description or fn.__doc__ or ""` —— **docstring 全文原样成为工具描述**，当前 `Args:` 块被模型当作描述正文读，可读性差。
> - `mcp/server/mcpserver/utilities/func_metadata.py` 中 `if structured_output is None and return_type_expr in (dict, list, ...) → return FuncMetadata(arg_model=...)` —— **返回 `dict` 就没有 `outputSchema`**。改用 `TypedDict` 注解即可自动发布（SDK 文档字符串中明确写明支持 TypedDict）。
> - `Annotated[str, Field(description="...")]` 的描述会原样出现在 `inputSchema.properties.<param>.description`（已实测），这是把参数口径交给模型的正确通道。

---

## 2. 现状盘点（实测数据）

### 2.1 代码结构

```
src/custommcp/
├── server.py        # 注册层：TOOLS 列表（函数 + permission 标签）、instructions、prompt 动态生成
├── prompts.py       # YAML 资产加载 + lint（命名规范/参数重名/未声明变量） + 渲染
├── errors.py        # ErrCode + ok()/fail() envelope
├── auth.py          # 静态共享令牌校验
├── templates/       # 6 个 YAML，19 条提示词
└── tools/           # 8 个域 26 个工具：text/time_utils/codec/data_format/calc/network/fileio/code_assist
```

注册层（`server.py`）现状：

```python
for fn, permission in TOOLS:
    server.tool(name=fn.__name__, description=None, annotations={
        "title": fn.__name__,            # 标题就是函数名，无信息量
        "readOnlyHint": permission in {"read"},
        "destructiveHint": False,
        "idempotentHint": permission != "write",
        "openWorldHint": permission == "external",
    })(fn)
```

问题：`description=None` → 回落到 docstring；`annotations.title` 直接用函数名（模型看到 `text_truncate` 而不是「文本截断」）；`permission` 标签只有 3 值，没有表达「沙箱内写」「出网」「需要令牌」这类差异。

### 2.2 `tools/list` 实测基线（26 个工具）

| 工具 | 描述字符 | schema 字符 | 有 outputSchema | 枚举参数（当前为自由 string） |
|---|---|---|---|---|
| text_truncate | 96 | 181 | 否 | — |
| text_split | 185 | 258 | 否 | `mode`(length/paragraph/regex) |
| text_normalize | 163 | 242 | 否 | — |
| text_diff | 87 | 180 | 否 | — |
| text_count | 53 | 84 | 否 | — |
| time_now | 121 | 140 | 否 | — |
| time_convert | 140 | 215 | 否 | — |
| time_format | 120 | 222 | 否 | — |
| time_add_days | 99 | 172 | 否 | — |
| codec_convert | 145 | 188 | 否 | `codec`(base64/hex/url/punycode)、`direction` |
| hash_compute | 89 | 138 | 否 | `algorithm`(md5…blake2b) |
| json_schema_validate | 106 | 132 | 否 | — |
| data_csv_preview | 118 | 189 | 否 | — |
| data_format_convert | 142 | 190 | 否 | `from_format`/`to_format` |
| markdown_table_render | 96 | 130 | 否 | — |
| calc_eval | 153 | 96 | 否 | — |
| unit_convert | 197 | 174 | 否 | — |
| fetch_url | 146 | 134 | 否 | — |
| dns_lookup | 66 | 92 | 否 | — |
| file_read | 99 | 181 | 否 | — |
| file_write | 95 | 179 | 否 | — |
| file_list | 93 | 130 | 否 | — |
| regex_test | 124 | 184 | 否 | `flags`(i/m/s/x) |
| cron_parse | 182 | 274 | 否 | — |
| uuid_generate | 77 | 124 | 否 | `version`(1/4) |
| lorem_generate | 145 | 170 | 否 | — |

**合计描述 3137 字符（≈ 2.3k token）承载 26 个工具，平均每工具 120 字符。** 参照业界经验值，一个工具描述在 600–1200 字符时路由准确率明显更高，低于 100 字符则模型只能靠工具名猜。

### 2.3 19 条提示词资产盘点

| 域 | 条数 | 模板 | 结构性缺口 |
|---|---|---|---|
| writing | 3 | summary / polish / notice | 无「邮件/周报/PRD/演讲稿」；无角色与读者设定 |
| translate | 3 | en-zh / zh-en / terminology | 无「本地化/代码注释/字幕/法律文本」；无输出格式约束 |
| engineering | 3 | code-review / commit-message / bug-report | 无「测试用例生成/重构建议/性能优化/SQL/正则」；review 维度固定四维不可选 |
| planning | 4 | wbs / meeting-notes / research-outline / adr | 无「风险评估/OKR/甘特/决策矩阵/复盘」 |
| interview | 3 | resume-bullet / self-intro / mock-followup | 无「JD 匹配/笔试/反问/薪资谈判/离职」 |
| support | 3 | ticket-classify / reply-draft / faq-extract | 无「投诉升级/退款/催办/知识库写作」 |

模板 schema 现状（`prompts.py`）：仅 `name/description/arguments/template`；lint 只校验命名规范、参数重名、模板非空、模板变量已声明。**没有对模板质量（是否含输出结构/约束/示例）的任何校验**。

---

## 3. 规范与最佳实践依据

### 3.1 关于「搜集网络资料」的说明（重要）

本次执行环境**无外网访问**，且提权审批通道故障，导致无法在本轮真正抓取网页：

```
$ curl -s -m 8 https://modelcontextprotocol.io/specification/2025-06-18/server/tools   -> 000（连接失败）
$ curl ... https://raw.githubusercontent.com/modelcontextprotocol/python-sdk/main/README.md -> 000
$ curl ... https://pypi.tuna.tsinghua.edu.cn/simple/                                   -> 000
提权执行（require_escalated）-> Rejected: Automatic approval review failed: invalid params,
                               code 2013, unknown model 'codex-auto-review'
```

因此本计划采用**双轨依据**：

- **一手依据（已核验）**：本机安装的 `mcp` 2.4.1 / `mcp_types` 2.4.1 源码（`.venv/lib/python3.13/site-packages/mcp/**`），它直接对应本项目声明的 **MCP 2026-07-28 修订版**协议类型定义（`Tool.description`、`Tool.input_schema`、`Tool.output_schema`、`ToolAnnotations`），是最权威且与代码完全一致的依据。
- **二手依据（经验性，需联网复核）**：业界工具描述最佳实践（Anthropic / OpenAI / Google 的 function-calling 提示工程指南、JSON Schema 最佳实践、MCP 官方 server 文档与社区工具集写法）。这些结论按记忆写入，并在 §13 给出**待联网核验清单**（URL + 要核验的具体结论）；网络恢复后逐条比对，冲突以官方规范为准。

### 3.2 依据 → 本项目动作对照

| 依据 | 结论要点 | 对本项目的动作 |
|---|---|---|
| MCP 规范：Tool = `name` + `description` + `inputSchema`(+`outputSchema`) + `annotations` | description 是模型选工具的唯一自然语言依据，必须自包含（不依赖外部文档） | 全面改写 7 段式描述（§6.1） |
| MCP 规范 2026-07-28：input/output 允许完整 JSON Schema 2020-12 关键字 | 可用 `enum`/`minimum`/`maximum`/`pattern`/`examples` | 枚举参数改 `Literal`，数值加 `ge/le`（§6.2） |
| MCP SDK 2.4.1 源码（`func_metadata`） | `Annotated`/`Field(description=...)` 会进 schema；`TypedDict` 返回注解会发布 `outputSchema`；裸 `dict` 不会 | 参数描述迁移 + 输出契约化（§6.2/§6.3） |
| 业界共识：描述应写「何时用/何时不用」 | 仅描述「是什么」会导致工具误用与串台 | 描述模板强制含「不适用（改用 X）」段 |
| 业界共识：枚举优于自由文本 + 服务端报错 | 自由字符串参数是模型错误的主要来源 | 7 个枚举参数全部 Literal 化（`flags` 见 §8 说明） |
| 业界共识：错误要可自纠 | 返回 `ok=false` 但不说「什么错、能不能重试」，模型会反复重试 | 错误码语义写进描述 + `retryable` 含义明确化（§6.4） |
| 业界共识：工具数越多路由越差 | 工具超过约 40 个后选择准确率下降 | 严格控制在 44 个以内；域分组 + instructions 索引 + 命名自解释 |
| Anthropic 提示工程指南：示例与格式约束显著提升输出一致性 | 每个工具给 1 个最小调用示例；提示词给输出结构 | 示例段 + 模板 v2 的 `output_contract`（§6.6） |

---

## 4. 差距分析（G1–G9）

| ID | 差距 | 证据 | 影响 | 优先级 |
|---|---|---|---|---|
| G1 | 描述缺「适用/不适用/边界/示例/错误语义」 | 实测描述平均 120 字符，最短 53 字符 | 模型选错工具、填错参数、错后反复重试 | P0 |
| G2 | 参数 schema 无描述、无 enum、无范围 | `inputSchema.properties` 仅 type/default | 单位/口径/取值域靠猜；`mode="paragraph"` 类错误高发 | P0 |
| G3 | 无 `outputSchema` | 26/26 `outputSchema=False` | 模型只能文本解析 JSON，易漏字段、字段名幻觉 | P0 |
| G4 | 工具覆盖存在明显场景空洞 | 无 API 调用、无 JSON 查询、无表格过滤聚合、无日期解析、无版本比较、无脱敏、无正则替换、无命名风格转换 | 真实任务频繁无工具可用，退化成模型硬算/硬猜 | P0 |
| G5 | 服务级 `instructions` 过弱 | 2 句 | 模型不知道域划分、不知道 file 工具需沙箱、不知道出网白名单 | P1 |
| G6 | 提示词模板结构简陋 | 仅 4 个字段 | 输出不稳定；模板之间质量不齐 | P1 |
| G7 | 提示词域覆盖窄 | 6 域 19 条，无数据分析/销售/HR/法务/教育/运维 | 「覆盖绝大多数场景」目标不达成 | P1 |
| G8 | 描述与实现易漂移 | 无任何描述/契约的自动化校验 | 改实现不改描述 → 模型被误导，且无 CI 拦截 | P0 |
| G9 | 错误契约弱 | `retryable` 仅个别工具设置，未在描述中解释 | 模型不知「网络抖动重试」vs「参数非法别重试」 | P1 |

---

## 5. 场景覆盖矩阵

下表是「覆盖绝大多数场景」的判定依据：把 agent 日常任务拆为 12 个场景族，逐族判定现有工具能否独立完成。

| # | 场景族 | 典型任务 | 现有覆盖 | 缺口 | 建议动作 |
|---|---|---|---|---|---|
| S1 | 文本处理与清洗 | 截断/切块/归一化/diff/统计 | 部分 | 无正则替换、无去重排序、无大小写/驼峰转换、无按宽度换行 | 新增 `text_regex_replace`、`text_unique_sort`、`text_case_convert`、`text_wrap` |
| S2 | 数据结构转换 | JSON↔YAML↔CSV、Markdown 表格 | 较好 | 无 JSONPath/JMESPath 查询、无 JSON 结构 diff、无 CSV 过滤/排序/聚合 | 新增 `data_json_query`、`data_json_diff`、`data_table_ops` |
| S3 | 数据洞察 | 描述统计、分组统计、占比 | 无 | 只能靠模型心算 | 新增 `calc_statistics`、`data_table_ops`（分组聚合） |
| S4 | 时间与日程 | 现在/换算/格式化/加天 | 部分 | 无「解析自然语言日期/ISO 变体」、无工作日加减、无时长格式化、无周数/季度 | 新增 `time_parse`、`time_business_days`、`time_duration`、`time_date_info` |
| S5 | 编码与摘要 | base64/hex/url/punycode、hash、Schema 校验 | 部分 | 无 base32、无 JWT 解析、无 URL 拼装、无 Unicode 转义 | 新增 `codec_base32`、`codec_jwt_decode`、`codec_url_build` |
| S6 | 计算与换算 | 四则、函数、单位换算 | 部分 | 无统计、无百分比变化、面积/体积/速度/数据量单位不全 | 新增 `calc_statistics`、`calc_percent_change`；扩充 `unit_convert` 单位表 |
| S7 | 网络与 API | 抓网页正文、DNS | 弱 | 只能 GET 且无自定义头；无 JSON API 调用；无状态码语义 | 扩展 `fetch_url`（headers/accept/超时）+ 新增 `http_request`（GET/HEAD/JSON API） |
| S8 | 文件与沙箱 | 读写列目录 | 部分 | 无 glob、无搜索、无追加、无结构化写入校验 | 新增 `file_glob`、`file_search`、`file_append`（删除默认禁用） |
| S9 | 代码辅助 | 正则测试、cron 解读、UUID | 部分 | 无语义化版本比较、无 stacktrace 解析、无 diff 统计 | 新增 `code_semver`、`code_stacktrace_parse`、`code_diff_stat` |
| S10 | 安全与隐私 | 敏感信息脱敏 | 无 | 常见刚需（日志/工单脱敏） | 新增 `text_redact`（手机号/邮箱/身份证/卡号） |
| S11 | 办公与业务写作 | 邮件、周报、PRD、汇报 | 部分（3 条 writing） | 无邮件/周报/OKR/复盘/竞品分析 | 提示词扩域（§9） |
| S12 | 分析与决策 | 调研、竞品、SWOT、决策矩阵 | 部分 | 无 SWOT、无评分矩阵、无风险清单 | 提示词扩域 + `planning/decision-matrix` |

**结论**：要覆盖绝大多数场景，S1–S10 中的 18 个缺口必须补（= 工具 26 → 44），S11/S12 通过提示词扩域解决。

---

## 6. 补充设计规范

### 6.1 工具描述统一模板（7 段式）

所有 44 个工具的 `description` 必须包含以下 7 段（顺序固定），**目标长度 600–1200 字符**，段落标题使用中文方括号以便人工快速扫读：

```
<一句话用途：动词开头，说明做什么>

【何时使用】<2–4 个具体触发场景，用「、」分隔>
【何时不用】<何时应改用哪个具体工具；没有替代的就写「无」>
【输入口径】<关键参数的单位/时区/编码/格式约定，例如「tz 为 IANA 名」「ts 为秒级 Unix」>
【输出结构】<ok=true 时 data 的关键字段；ok=false 时给出 error.code 列表与含义>
【限制】<字符上限/条数上限/精度/默认行为/幂等性>
【示例】<一行最小调用示例，JSON 片段>
```

**改造前**（`text_split` 现状）：

```
长文本切块。mode=length 固定长度切块；mode=paragraph 按空行切块；mode=regex 按正则切块。

Args:
    text: 待切块文本。
    mode: length | paragraph | regex。
    size: length 模式下的块大小（字符）。
    pattern: regex 模式下的分隔正则。
```

**改造后**（示意）：

```
把长文本按长度、段落或正则切块，用于分片处理与向量化前的预处理。

【何时使用】上下文超长需分片；按语义段落切分后逐段处理；按自定义分隔符（如 "\n---\n"）切日志或对话。
【何时不用】仅需截断头部请用 text_truncate；需要语义合并或摘要请用写作类提示词，不要用本工具替代理解。
【输入口径】text 为 UTF-8 文本；size 仅在 mode=length 生效（字符数，非字节）；pattern 仅在 mode=regex 生效，按 re.split 语义（分隔符本身不保留）。
【输出结构】ok=true -> data={chunks: string[], count: int}；ok=false -> error.code 属于 {INVALID_INPUT（size<=0、pattern 缺失或正则非法）, UNSUPPORTED（mode 非法）, TOO_LARGE（text 超 20 万字符）}。
【限制】text 上限 200000 字符；paragraph 模式按空行（\n\s*\n）切分并去除首尾空白，空段丢弃；结果为纯字符级切分，不做语义合并。
【示例】{"text": "A段\n\nB段", "mode": "paragraph"} -> chunks=["A段","B段"]
```

**写作约束（写进 lint）**：

- 禁止出现 `Args:` / `Returns:` 等 Google 风格块（参数说明一律进 schema）；
- 必须包含 `【何时使用】`、`【何时不用】`、`【输出结构】`、`【限制】`、`【示例】` 五个标记；
- 禁止在描述里承诺未实现的行为（如「自动处理编码错误」）；
- 禁止出现具体人名/公司名/内部系统名；
- 中文描述 + 关键英文术语保留原文（如 `outputSchema`、`IANA`）。

### 6.2 参数契约规范（写进 `inputSchema`）

1. **每个参数都有 description**，格式：`含义 + 单位/格式 + 默认值 + 边界`，例：
   `"max_chars": "保留的最大字符数（不含后缀）；默认 2000，上限 200000，超长返回 TOO_LARGE"`。
2. **枚举参数改 `Literal`**：

   | 参数 | 现类型 | 改为 |
   |---|---|---|
   | `text_split.mode` | `str` | `Literal["length","paragraph","regex"]` |
   | `codec_convert.codec` | `str` | `Literal["base64","hex","url","punycode"]` |
   | `codec_convert.direction` | `str` | `Literal["encode","decode"]` |
   | `hash_compute.algorithm` | `str` | `Literal["md5","sha1","sha256","sha512","blake2b"]` |
   | `data_format_convert.from_format/to_format` | `str` | `Literal["json","yaml","csv"]` |
   | `uuid_generate.version` | `int` | `Literal[1,4]` |
   | `regex_test.flags` | `str` | 保持 str（组合值过多），描述中列明允许字符 `i/m/s/x` 及非法字符返回 INVALID_INPUT |

3. **数值加边界**：`max_chars`/`size` → `Field(ge=1, le=200_000)`；`count` → `ge=1, le=100`；`words` → `le=2000`；`max_rows` → `le=200`；`days`/`delta` 允许负。
4. **可选参数显式**：`pattern: str | None = None` 保留，但描述写明「仅 mode=regex 需要」。
5. **示例进 schema**：对 `codec`、`flags` 这类枚举参数，description 里给一个取值示例。

### 6.3 输出契约规范（`outputSchema`）

- 新建 `src/custommcp/schemas.py`，定义统一 envelope 与各工具 `TypedDict`：

  ```python
  class ToolError(TypedDict):
      code: Literal["INVALID_INPUT","NOT_FOUND","UNSUPPORTED","TOO_LARGE","INTERNAL"]
      message: str
      retryable: bool

  class ToolOk(TypedDict):          # ok=True 分支
      ok: Literal[True]
      data: dict

  class ToolErr(TypedDict):
      ok: Literal[False]
      error: ToolError
  ```

- 每个工具函数返回注解改为 `ToolOk | ToolErr`，SDK 即自动发布 `outputSchema`（已实测 `TypedDict` 路径可行）；进一步可为每个工具定义具体 data TypedDict 以获得字段级描述。
- **向后兼容**：`data` 的字段名与结构**完全不变**，只新增 `structuredContent` 通道；现有客户端读 `content` 里的 JSON 不受影响。
- `outputSchema` 里的字段 description 同步给出字段语义（如 `chunks: 切分后的文本块，按出现顺序`）。

### 6.4 错误语义规范

统一 5 个错误码的对外语义（写进每个工具的「输出结构」段 + 一份 `docs/error-codes.md`）：

| code | 含义 | retryable | 模型应做 |
|---|---|---|---|
| `INVALID_INPUT` | 参数非法/格式错/取值越界 | false | 改参数后重试，不要原样重试 |
| `UNSUPPORTED` | 该模式/单位/域名不被支持 | false | 换工具或换策略（如改用 `text_truncate`） |
| `NOT_FOUND` | 目标不存在（文件/域名/字段） | false | 先用 `file_list`/`data_csv_preview` 确认存在 |
| `TOO_LARGE` | 超过体积/条数上限 | false | 先用切块/过滤工具缩减输入 |
| `INTERNAL` | 服务端/网络异常 | true | 可原样重试不超过 2 次，仍失败则报告用户 |

### 6.5 服务级 `instructions` 升级（不超过 1200 字符）

新内容包含 5 块：

1. **服务定位**：与业务无关的通用工具集，全部只读/幂等（除 `file_write`）；
2. **域索引**：文本/时间/编码/数据/计算/网络/文件/代码 八域 + 代表工具名，让模型先定位域；
3. **三条黄金链路**（示例教组合）：
   - 表格分析：`data_csv_preview` -> `data_table_ops` -> `markdown_table_render`
   - 长文处理：`text_normalize` -> `text_split` -> 分块处理 -> `text_count`
   - 外部信息：`fetch_url`（或 `http_request`）-> `text_truncate` -> 引用原文
4. **硬约束**：文件工具需服务端配置沙箱根；出网受白名单限制；所有输入有长度上限，先切分再处理；
5. **失败处理**：收到 `ok:false` 时按 §6.4 表决策，不要重复同一失败调用。

### 6.6 提示词模板 v2 schema

`templates/*.yaml` 升级为：

```yaml
- name: engineering/code-review/v2
  description: 代码评审 checklist：正确性、可读性、安全、性能四维度
  role: 资深工程师（10 年以上，主导过大型系统评审）   # 新增：角色锚定
  tags: [engineering, review]                        # 新增：可检索标签
  arguments:
    - name: code
      description: 待评审代码
      required: true
  template: |
    <正文：任务说明 + 硬性约束 + 输出结构 + 禁止项>
  output_contract: |                                  # 新增：输出必须满足的结构
    四个维度各一节；每节不超过 6 条；每条含「问题 + 位置 + 建议」；末尾一行总体结论。
  do_not:                                             # 新增：明确禁止
    - 不得编造未在代码中出现的行号
    - 不得给出未验证的性能结论
```

lint 增强（`prompts.py::_lint`）：

- `name` 必须 `域/名/vN` 三段式，域在 12 个受控域白名单内；
- 必须有 `role` 与 `output_contract`；
- `do_not` 至少 1 条（可为空数组但需显式写 `[]`）；
- `arguments` 中 `required:true` 的参数必须在模板中出现；
- 模板字数上限 4000 字符（防上下文膨胀）；
- 同一域下模板名不重复（已有）；跨版本升级保留 `v1`（不回删）。

### 6.7 Token 预算

| 项 | 现状 | 目标 | 依据 |
|---|---|---|---|
| 工具描述总量 | 3137 字符 | 44 个 × 约 800 ≈ 35k 字符（≈ 25k token） | 需配合「工具数上限 44」与 instructions 索引；必要时对低频工具描述压缩到 500 字符 |
| 参数 schema 描述 | 0 | 每个工具约 +400 字符 | 直接提升填参准确率，ROI 最高 |
| instructions | 约 80 字符 | 不超过 1200 字符 | 一次性投入，长期收益 |
| 提示词模板 | 19 × 134 ≈ 2.5k 字符 | 45 × 600 ≈ 27k 字符 | 提示词按需拉取（prompts/get），不进常驻上下文，成本可接受 |

> 风险控制：若实测客户端上下文压力大，可将工具描述拆为「首行摘要（不超过 120 字符）+ 折叠详情」，或把低频域（文件/代码辅助）合并为聚合工具。**在实测前不激进压缩**。

---

## 7. 实施路线图

> 每个批次独立可交付、可回滚；每批次结束跑 `uv run pytest -q` + 新增的 lint 用例。

### B0 基线与质量门禁（0.5–1 人日）

| 项 | 内容 |
|---|---|
| 产出 | `tests/test_tool_contracts.py`：描述段标记完整性、长度区间、无 `Args:`、参数 100% 有 description、枚举参数必须枚举、outputSchema 必须存在、工具名规范 |
| 产出 | `scripts/dump_tools.py`：导出 `tools/list` 快照 JSON 到 `$BB_THREAD_STORAGE`，用于 diff 审阅 |
| 产出 | `docs/error-codes.md`：错误码语义表（§6.4） |
| 验收 | lint 用例先以「白名单豁免」方式落地（存量工具打豁免标记），B1/B2 完成后移除豁免、全部强制 |
| 风险 | 无（纯新增，不改行为） |

### B1 描述与参数契约增强（3–4 人日）— **收益最高批次**

| 项 | 内容 |
|---|---|
| 范围 | 26 个现有工具：7 段式描述 + `Annotated[..., Field(description=...)]` + `Literal` 枚举 + 数值 `ge/le` + `annotations.title` 改中文短名 |
| 改动文件 | `src/custommcp/tools/*.py`（全部 8 个）、`src/custommcp/server.py`（注册层） |
| 关键点 | 描述必须与实现一致（改描述时同步核对代码常量：上限值、默认值、允许枚举） |
| 验收 | B0 lint 全绿（无豁免）；`tools/list` 快照人工审阅；模型填参准确率（§10 评测集）≥ 85% |
| 回滚 | 单文件回滚；改动零逻辑风险 |

### B2 输出契约化（2–3 人日）

| 项 | 内容 |
|---|---|
| 范围 | `src/custommcp/schemas.py` 新建；26 个工具返回注解改为 `ToolOk | ToolErr`；`data` 字段结构与命名保持不变 |
| 关键点 | SDK 会对结构化输出做校验，注解与实际返回必须严格一致，否则调用报错 → 用测试覆盖每个工具的成功路径 |
| 验收 | `tools/list` 中 26/26 存在 `outputSchema`；全部单测通过；老客户端（只读 `content`）行为不变 |
| 风险 | 注解与实现漂移（用测试兜住） |

### B3 场景补齐：新增 18 个工具（4–6 人日）

| 批次 | 新增工具（建议名） | 目的 |
|---|---|---|
| B3a 文本/数据 | `text_regex_replace`、`text_unique_sort`、`text_case_convert`、`text_wrap`、`data_json_query`、`data_json_diff` | 覆盖 S1/S2 缺口 |
| B3b 表格/统计 | `data_table_ops`（筛选/排序/分组聚合）、`calc_statistics`、`calc_percent_change` | 覆盖 S3/S6 缺口（模型不再心算） |
| B3c 时间 | `time_parse`、`time_business_days`、`time_duration`、`time_date_info` | 覆盖 S4 缺口 |
| B3d 网络/文件/代码 | `http_request`、`file_glob`、`code_semver`、`code_stacktrace_parse`、`text_redact`、`codec_url_build` | 覆盖 S7/S8/S9/S10 缺口 |
| 每工具要求 | 7 段式描述 + `TypedDict` 输出 + 单测（含错误路径）≥ 4 条 | 与现有 26 个同标准 |
| 验收 | 工具总数 = 44；B0 lint 全绿；S1–S10 覆盖矩阵无空缺；总单测 ≥ 120 且全绿 |

### B4 提示词资产扩充（3–4 人日）

| 项 | 内容 |
|---|---|
| 范围 | 模板 schema 升级（§6.6）+ lint 增强；19 → 45+ 条；域扩到 12 个 |
| 新增域 | `data-analysis`（指标口径、SQL/表格分析、图表结论）、`ops`（故障排查 runbook、上线检查单）、`sales`（客户沟通、报价、跟进）、`hr`（JD、绩效面谈、离职沟通）、`legal-risk`（合同要点抽取、合规自查）、`edu`（课程大纲、题目生成） |
| 存量升级 | 现有 19 条升到 v2：补 `role`/`output_contract`/`do_not`；`engineering/code-review` 的四维度改为参数化（新增 `focus` 参数） |
| 验收 | 模板 lint 全绿；`prompts/list` 描述覆盖每条用途；抽查 5 条渲染结果符合契约 |

### B5 服务级引导与文档（1–2 人日）

| 项 | 内容 |
|---|---|
| 范围 | `instructions` 重写（§6.5）；README 更新（工具表 26→44、提示词表 19→45、新增「如何扩展工具」一节）；`docs/tool-authoring.md`（本规范落地版） |
| 验收 | 用 `scripts/test_agent.py` 做 30 条自然语言查询的路由评测（§10），工具选择正确率 ≥ 90% |

### 批次依赖与并行

```
B0 -> B1 -> B2 --+
 |               +-> B5 -> 收尾（README + 快照 + 评测）
 +---------------+
B3（新增 18 工具，可与 B1/B2 并行，需复用 B1 描述规范与 B2 schemas.py）
B4（提示词，独立，可全程并行）
```

---

## 8. 新增工具清单（详细规格要点）

> 下列每个工具给出：用途 / 关键参数 / 输出字段 / 错误点 / 归属域。实现时按 §6.1 的 7 段式写描述。

| 工具 | 用途 | 关键参数 | data 关键字段 | 特有错误点 |
|---|---|---|---|---|
| `text_regex_replace` | 正则查找替换（可全局、可引用分组） | `text`,`pattern`,`replacement`,`count`,`flags` | `result`,`replacements`(次数),`groups` | 正则非法；分组引用不存在 |
| `text_unique_sort` | 去重 + 稳定排序（可按自然序/数值） | `text`,`mode`(unique/dedupe/sort),`order`,`numeric`,`case_sensitive` | `items`,`removed` | — |
| `text_case_convert` | 命名风格互转（snake/camel/kebab/pascal/upper/lower） | `text`,`target`（枚举 6 值） | `result`,`style` | — |
| `text_wrap` | 按宽度（列数/字符数）换行，中英文混排感知 | `text`,`width`,`break_long_words` | `lines`,`line_count` | — |
| `data_json_query` | JSON 查询（JSONPath-lite：`$.a.b[0].c` + 过滤） | `data`,`path`,`multiple` | `matches`,`count` | 路径不存在（NOT_FOUND）；语法错（INVALID_INPUT） |
| `data_json_diff` | 两个 JSON 的结构化差异（键增删改、数组长度差） | `data_a`,`data_b`,`ignore_order` | `added`,`removed`,`changed`,`equal` | — |
| `data_table_ops` | CSV 过滤/排序/分组聚合/去重 | `csv_text`,`op`(filter/sort/group/dedupe),`column`,`where`,`order`,`agg` | `rows`,`row_count`,`summary` | 列不存在（NOT_FOUND）；where 表达式非法 |
| `calc_statistics` | 描述统计：均值/中位数/分位/标准差/极值 | `numbers`,`percentiles` | `count`,`mean`,`median`,`stddev`,`min`,`max`,`p{n}` | 空数组（INVALID_INPUT） |
| `calc_percent_change` | 百分比变化/增长率/占比 | `old`,`new`,`base` | `absolute_change`,`percent_change`,`ratio` | 除零 |
| `time_parse` | 解析多种日期写法（ISO8601、`2024/03/05`、`3月5日`、RFC2822） | `text`,`assume_tz` | `iso`,`timestamp`,`components` | 无法解析（INVALID_INPUT） |
| `time_business_days` | 工作日加减（可选节假日表） | `ts`,`days`,`direction`,`holidays` | `result_ts`,`skipped` | — |
| `time_duration` | 秒/毫秒 -> 「1天2小时3分」及 ISO-8601 duration | `seconds`,`format`(human/iso) | `human`,`iso8601` | — |
| `time_date_info` | 日期属性：星期、ISO 周数、季度、是否闰年、年内第几天 | `ts`,`tz` | `weekday`,`iso_week`,`quarter`,`day_of_year`,`is_leap_year` | — |
| `http_request` | 只读 HTTP（GET/HEAD）调用 JSON API，带自定义头 | `url`,`method`(GET/HEAD),`headers`,`timeout`,`max_chars` | `status`,`headers`,`json`（若为 JSON）,`text`,`truncated` | 域名不在白名单（UNSUPPORTED）；非 2xx 仍返回 ok=true 并带 status；超时（INTERNAL/retryable） |
| `file_glob` | 沙箱内按 glob 模式查找文件 | `pattern`,`path`,`limit` | `matches` | 模式非法 |
| `code_semver` | 语义化版本比较（支持 prerelease） | `version_a`,`version_b` | `comparison`(-1/0/1),`parsed` | 版本格式非法 |
| `code_stacktrace_parse` | 解析 Python/Java/Go 堆栈 -> 结构化帧 | `trace` | `language`,`frames`,`exception` | 无法解析时返回 best-effort 而非报错 |
| `text_redact` | 敏感信息脱敏（手机号/邮箱/身份证/银行卡/IP） | `text`,`types`（枚举多选） | `redacted`,`counts` | — |
| `codec_url_build` | URL/查询串拼装（编码、排序） | `base_url`,`params`,`encode` | `url` | — |

---

## 9. 提示词资产扩充清单（19 -> 45+）

| 域 | 现有 | 新增（示例） | 目标条数 |
|---|---|---|---|
| writing | 3 | 邮件（正式/催办/道歉）、周报、月度汇报、PRD 草稿、演讲稿/分享稿、公告 | 9 |
| translate | 3 | 本地化（i18n 术语一致性）、代码注释、字幕/音译、学术摘要中译 | 7 |
| engineering | 3 | 测试用例生成、重构方案评审、性能优化建议、SQL/查询优化、接口文档、发布说明 | 9 |
| planning | 4 | 风险评估清单、OKR/KPI、里程碑甘特、决策矩阵、复盘（Retro）、干系人沟通计划 | 9 |
| interview | 3 | JD 匹配度分析、笔试题（按岗位）、反问面试官、薪资谈判话术、离职/转岗沟通 | 7 |
| support | 3 | 投诉升级流程、退款/赔偿话术、催办与跟进、FAQ 知识库写作、多语言客服 | 7 |
| data-analysis | 0 | 指标口径定义、SQL 分析、图表结论解读、AB 实验结论、指标异动归因 | 6 |
| ops | 0 | 故障排查 runbook、上线检查单、变更评审、容量评估、值班交接 | 6 |
| sales | 0 | 客户分层沟通、报价说明、商机跟进摘要、竞品对比话术、流失挽回 | 5 |
| hr | 0 | JD 撰写、绩效面谈反馈、招聘评估、入离职清单 | 5 |
| legal-risk | 0 | 合同要点抽取、合规自查、隐私影响评估（PIA）、风险条款改写 | 5 |
| edu | 0 | 课程大纲、练习题生成（含答案与解析）、知识点讲解、错题归因 | 5 |
| **合计** | **19** | **新增约 50** | **约 69（保守取 45–50 上线）** |

上线策略：**先做 45 条**（每域 3–4 条代表性模板，验证模板 v2 结构有效后按需扩到 60+）。

---

## 10. 测试与质量门禁

### 10.1 自动化 lint（`tests/test_tool_contracts.py`）

断言清单：

1. 每个工具描述包含 `【何时使用】/【何时不用】/【输出结构】/【限制】/【示例】`；
2. 描述长度在 [400, 1600] 字符；
3. 描述不含 `Args:`、`Returns:`、`TODO`；
4. `inputSchema` 每个属性都有 `description`；
5. 枚举类参数必须是 `enum`（用 `Literal` 或显式 `json_schema_extra`）；
6. `outputSchema` 存在且 `ok` 为必填；
7. 工具名匹配 `^[a-z][a-z0-9_]{2,31}$`，且不与既有名字冲突；
8. 文档化上下限（如 `max_chars` 上限 200000）与代码常量一致（用 `inspect` 读取模块常量做断言，防止描述漂移）。

### 10.2 提示词 lint（`prompts.py::_lint` 增强）

命名三段式、域白名单、`role`/`output_contract` 必填、`do_not` 存在、模板变量闭合、模板长度上限、版本号单调。

### 10.3 行为评测（`scripts/eval_tools.py`，新增）

- 评测集：30–50 条中文自然语言请求（覆盖每个域），标注「应选工具 + 应填关键参数」。
- 指标：工具选择准确率、参数填参正确率（关键参数）、首次调用成功率。
- 目标：路由 ≥ 90%，填参 ≥ 85%；改造前后对比，**作为 B1/B5 的验收证据**。
- 执行方式：复用 `scripts/test_agent.py` 的 function-calling 驱动，不依赖真实业务系统。

### 10.4 回归保护

- `tools/list` 快照（`scripts/dump_tools.py`）纳入版本管理，变更需在 PR 中附快照 diff —— 描述改动「可见化」，评审者能看出语义变化。
- 每个工具至少 4 条单测（成功路径 + 至少 2 个错误路径 + 边界）。当前 45 条 -> 目标 ≥ 120 条。

---

## 11. 风险与取舍

| 风险 | 影响 | 缓解 |
|---|---|---|
| 描述膨胀导致上下文成本上升 | 每次 `tools/list` 都携带全部描述 | 域分组 + instructions 索引；低频工具描述控制在 500–600 字符；实测客户端上下文预算后再定上限 |
| 工具数增至 44 造成路由退化 | 选择错工具 | instructions 提供域索引与三条黄金链路；用 §10.3 评测集把关；超过 44 前先评估「合并低频工具」 |
| 描述与实现漂移 | 模型被误导，产生难排查的错误 | lint 断言上下限常量一致 + 快照 diff 评审 + 每个工具的错误码在描述中写明 |
| `Literal` 过窄挡住合法用法 | 合法调用被 schema 拒绝 | 只对**真正封闭**的枚举用 Literal；开放式取值保持 `str` + 描述说明 |
| `outputSchema` 校验失败 | 结构化输出报错 | 注解与实现严格对齐，单测覆盖每条返回路径；必要时用 `total=False` 的 TypedDict 容忍可选字段 |
| `INTERNAL`/`retryable` 语义不一致 | 模型错误重试 | §6.4 表 + 每个工具描述显式声明；lint 检查 `retryable` 仅出现在 INTERNAL/网络类 |
| 双语策略不一致 | 中英模型理解偏差 | 统一「中文描述 + 关键英文术语原文」；新增工具强制走同一模板评审 |
| 网络依赖的工具不可用 | 白名单内外行为差异 | `fetch_url`/`http_request` 描述中说明白名单存在性与失败含义 |

---

## 12. 附录 A：26 个现有工具的逐个增强要点

| 工具 | 主要增强点（描述 / 参数 / 输出） |
|---|---|
| `text_truncate` | 说明「按字符非字节」；加「何时不用」（要保留结构请用 text_split）；参数 `max_chars` 标上限 200000；输出 `truncated`/`original_chars` 语义 |
| `text_split` | 三种 mode 的切分语义差异（paragraph 丢空段、regex 是否保留分隔符）；`pattern` 仅 regex 生效 |
| `text_normalize` | 明确「仅做全半角与空白处理，不做 Unicode 规范化（NFC/NFD）」；三开关相互独立 |
| `text_diff` | 输出为 unified diff，无行号信息（需 code_diff_stat 补）；按行比较，不做空白敏感标记 |
| `text_count` | 明确 CJK 按字、英文按词元；空文本 `lines` 计 1 的口径 |
| `time_now` | `tz` 为 IANA 名；返回含 unix_ts 与 utc_offset |
| `time_convert` | 说明 `from_tz` 仅在 ts=None 时生效（现状易误解）；补夏令时说明 |
| `time_format` | `fmt` 为 strftime 格式；给出常用格式串示例（date/iso/week） |
| `time_add_days` | 说明按自然日（跨夏令时可能非 24h）；`days` 可负 |
| `codec_convert` | hex 解码需偶数长度、base64 需合法 padding；url 为百分号编码；punycode 仅 ASCII 域 |
| `hash_compute` | 注明 md5/sha1 非安全用途；blake2b 默认 64 字节摘要 |
| `json_schema_validate` | draft 2020-12 子集；区分「文档非法」与「schema 非法」两种 INVALID_INPUT；校验失败返回 `ok=true, valid=false` |
| `data_csv_preview` | 明确「首行为表头」；类型推断只识别 int/float/bool/str；ragged 行说明 |
| `data_format_convert` | CSV 输出需对象列表；YAML 用 safe_load/safe_dump（不支持锚点与自定义 tag） |
| `markdown_table_render` | 上限 50 列 × 500 行；`|` 转义为 `\vert`；换行转 `<br>` |
| `calc_eval` | 白名单函数清单；不支持变量赋值/比较/字符串；`2**1000` 限制 |
| `unit_convert` | 单位表全列出；storage 按 1024；温度单独规则；跨类别返回 UNSUPPORTED |
| `fetch_url` | 仅 GET；HTML 会去标签（正文抽取，非全文）；体积 1MB 上限；白名单说明；非 2xx 仍返回 ok=true + status_code |
| `dns_lookup` | 正向解析；返回 IPv4/IPv6 去重列表；失败为 NOT_FOUND(retryable) |
| `file_read` | 需配置沙箱根；`offset` 为字符偏移；上限 100000 字符；非 UTF-8 以 replace 解码 |
| `file_write` | 覆盖写（破坏性语义，`destructiveHint` 应为 true）；自动建父目录；1MB 上限 |
| `file_list` | 结果上限 1000 条并截断；排序为「目录在前」；modified 为本地无时区 ISO |
| `regex_test` | 匹配上限 100 条；`flags` 允许 i/m/s/x；输出含分组与高亮预览（不超过 2000 字符） |
| `cron_parse` | 5 段语义与 dom/dow「或」规则；搜索上限 400 天；`tz` 为计算时区 |
| `uuid_generate` | v4 随机、v1 含 MAC 与时间戳（不建议用于安全用途） |
| `lorem_generate` | 同一 `seed` 输出可复现；句长 8–14 词 |

> 表中「增强点」是描述内容的事实依据来源，**必须与代码常量逐一核对后再写入描述**，避免描述承诺超出实现（这是最容易被评审挑出的问题）。

---

## 13. 附录 B：网络恢复后需抓取并核验的资料清单

| # | 来源 | 要核验的结论 | 用途 |
|---|---|---|---|
| 1 | `https://modelcontextprotocol.io/specification/2026-07-28/server/tools` | Tool 的 `description`/`inputSchema`/`outputSchema`/`annotations` 字段的正式语义与必填性 | 确认 7 段式描述不与规范冲突；确认 `outputSchema` 用法 |
| 2 | `https://modelcontextprotocol.io/specification/2026-07-28/server/prompts` | prompt 模板的命名/参数/内容约定 | 模板 v2 schema 的规范依据 |
| 3 | MCP 官方文档「Server → Tools」最佳实践页 | 官方推荐的工具描述写法与示例 | 描述模板校准 |
| 4 | Anthropic 官方文档：Tool use overview / Writing tools for LLMs | 描述结构（何时用/何时不用/示例）、命名建议、参数 schema 建议 | §6.1/§6.2 校准 |
| 5 | OpenAI function calling 文档 | 严格 schema（`additionalProperties:false`、enum）、示例要求 | 是否需要补 `additionalProperties` 与严格模式 |
| 6 | JSON Schema 2020-12 规范 | `enum`/`minimum`/`pattern`/`examples` 关键字用法 | 参数边界与示例进 schema |
| 7 | 社区通用工具集（awesome-mcp-servers 等）的 text/time/encoding 类工具实现 | 常见场景清单与工具粒度 | 校准 §5 覆盖矩阵与 §8 清单 |
| 8 | OWASP 敏感信息识别规则集 | 手机号/身份证/银行卡/邮箱正则与掩码策略 | `text_redact` 实现依据 |
| 9 | IANA tzdb / RFC 5545 / RFC 3339 | 时区与 cron 语义、ISO-8601 duration 写法 | `time_*` 工具描述与实现依据 |
| 10 | 语义化版本规范 semver.org 2.0 | 版本比较与 prerelease 规则 | `code_semver` 依据 |

核验方式：每条结论在本文件 §3.2 表格中标注「已核验 / 待核验」，冲突时以官方规范（MCP 规范 + 官方 SDK 行为）为准，并在 PR 描述中说明差异。

---

## 14. 决策点（需确认后开工）

| # | 决策项 | 建议 | 影响 |
|---|---|---|---|
| D1 | 是否同时新增工具与只增强描述 | **同时做，但分批**（B1+B2 提升存量，B3 扩品类） | 只做描述则覆盖不了 S3/S7/S10 等硬缺口 |
| D2 | 工具总数上限 | **44**，超过需合并 | 路由准确率与 token 成本 |
| D3 | 描述语言 | 中文为主、关键英文术语保留 | 面向国内使用者，同时兼容英文模型 |
| D4 | `outputSchema` 是否改变 envelope | **不改变** `{ok,data\|error}`，仅新增结构化通道 | 向后兼容 |
| D5 | 是否引入 `additionalProperties:false` | 暂不（MCP 客户端差异大），但枚举与边界强制 | 兼容性 vs 严格性 |
| D6 | 文件删除类工具 | **本轮不做**（保持只读/追加），写工具语义标注 destructive | 安全面 |
| D7 | 是否需要联网抓资料 | **需要**：B1 前完成附录 B 的 1–6 项核验；当前环境无外网，需开通网络或由人工提供 | 描述与规范的贴合度 |
| D8 | 提示词扩到多少条 | 先 45，按效果再扩到 60+ | 维护成本 |

---

## 15. 建议的起手动作（本周可做）

1. 确认 §14 的 D1–D8 决策项；
2. 开通网络（或人工提供附录 B 的资料），完成规范核验并回填 §3.2；
3. 落 B0：写 `tests/test_tool_contracts.py`（先带存量豁免）+ `scripts/dump_tools.py` + `docs/error-codes.md`；
4. 落 B1 的「样板工具」`text_split` + `codec_convert`（覆盖三种 mode / 三种 codec 的描述范式），评审通过后按同一模板批量推其余 24 个；
5. 并行启动 B4 的模板 v2 schema 与 3 条样板模板（`writing/email/v1`、`engineering/test-design/v1`、`data-analysis/metric-definition/v1`）。

---

## 16. 附：本轮实测命令（可复现）

```bash
# 工具描述/参数 schema 基线
uv run python - <<'PY'
import asyncio, json
from custommcp.server import build_server
s = build_server()
async def m():
    for t in await s.list_tools():
        print(t.name, len(t.description or ''), len(json.dumps(t.input_schema, ensure_ascii=False)), bool(t.output_schema))
asyncio.run(m())
PY

# 参数 description 是否进入 inputSchema（已验证：会）
uv run python - <<'PY'
from typing import Annotated
from pydantic import Field
from mcp.server.mcpserver.utilities.func_metadata import func_metadata
def f(text: Annotated[str, Field(description="待处理文本")]):
    return {"ok": True}
print(func_metadata(f).arg_model.model_json_schema())
PY
```


---

## 17. 执行记录（2026-12-27，激进方案：直接上 60+ 工具）

决策：采纳「激进：直接上 60+ 工具」，实测落地 **72 个工具 · 47 条提示词 · 141 条单测**（原 26/19/45）。

### 17.1 实际产出

| 批次 | 计划 | 实际 | 状态 |
|---|---|---|---|
| 基座 | 新增 `src/custommcp/schemas.py`（`ToolError` / `ToolResult` 非泛型 TypedDict），`errors.py` 接入 | 完成；实测泛型 TypedDict 会被 SDK 包成 `{"result": ...}`，故采用非泛型 | 完成 |
| B1 描述与参数契约 | 26 个工具 7 段式描述 + 参数 description + Literal + ge/le | **72 个工具全部**改造；描述长度 250–1600（实测最短 268、最长 577、均值 415）；参数 100% 带 description；14 个枚举参数 schema 出现 `enum` | 完成 |
| B2 输出契约 | TypedDict → `outputSchema` | 72/72 发布 `outputSchema`（`ok`/`data`/`error` 三字段必现） | 完成 |
| B3 新增工具 | +18 | **+46**（26 → 72）：文本 +7、时间 +5、编码 +5、数据 +8、计算 +8、网络 +3、文件 +4、代码 +6 | 完成（超额） |
| B4 提示词资产 | 19 → 45+，模板 v2 | **47 条 / 12 个域**；模板 v2 增加 `role`/`tags`/`output_contract`/`do_not`，渲染时自动拼成「角色-任务-输出-禁止」四要素；lint 增加受控域、必填字段、参数双向一致性、长度上限 | 完成 |
| B5 instructions 与文档 | 重写 instructions、README、编写规范 | `instructions` 覆盖 8 域索引 + 三条黄金链路 + 错误语义 + 硬约束（≤2000 字符）；新增 `docs/tool-authoring.md`、`docs/error-codes.md`；README 全面更新 | 完成 |
| 质量门禁 | 契约 lint + 单测 | `tests/test_tool_contracts.py`（14 例）+ `tests/test_tools_p2.py`（71 例）+ `tests/test_prompts.py`（11 例）+ 原有 45 例 = **141 例全绿** | 完成 |

### 17.2 与原计划的偏差

1. **工具数超出计划**（72 > 44）：因用户选择激进方案，且新增工具多为纯本地、无副作用、实现成本低。风险是路由准确率下降——缓解手段是 `instructions` 的域索引 + 工具名自解释 + 评测脚本（`scripts/eval_tools.py` 待建，见 §17.4）。
2. **`outputSchema` 用非泛型 TypedDict**：泛型 `ToolResult[T]` 会被 SDK 判定为未包装泛型，结构化输出退化为 `{"result": {...}}`（实测）。改用「非泛型 envelope + `data` 为开放对象」，换取 envelope 契约准确、字段级 `data` schema 留待后续按需细化。
3. **描述长度低于原计划上限**（均值 415 字符 vs 目标 600–1200）：优先保证 6 个必备段落齐全与描述总量可控；后续可按域补充「组合建议」段落。
4. **提示词 47 条而非 60+**：模板 v2 结构验证有效后再扩，避免低质量条目稀释资产。

### 17.3 新增工具清单（46 个）

| 域 | 新增 |
|---|---|
| 文本 | `text_regex_replace`、`text_unique_sort`、`text_case_convert`、`text_wrap`、`text_redact`、`text_similarity`、`text_markdown_lint` |
| 时间 | `time_parse`、`time_business_days`、`time_duration`、`time_date_info`、`time_diff` |
| 编码 | `codec_base32`、`codec_jwt_decode`、`codec_url_build`、`codec_url_parse`、`codec_unicode_escape` |
| 数据 | `data_json_query`、`data_json_diff`、`data_table_ops`、`data_flatten`、`data_xml_parse`、`data_toml_parse`、`data_ini_parse`、`data_chart_spec` |
| 计算 | `calc_statistics`、`calc_percent_change`、`calc_number_format`、`calc_ratio`、`calc_compound_interest`、`calc_weighted_average`、`calc_gcd_lcm`、`calc_round_to`（并扩充 `unit_convert` 的面积/体积/速度类别） |
| 网络 | `http_request`、`http_status_lookup`、`http_link_check`（并扩展 `fetch_url` 的 headers/accept） |
| 文件 | `file_append`、`file_glob`、`file_search`、`file_stat` |
| 代码 | `code_semver`、`code_stacktrace_parse`、`code_diff_stat`、`code_sql_format`、`code_json_format`、`code_toc` |

### 17.4 未完成 / 下一步

| # | 事项 | 说明 | 优先级 |
|---|---|---|---|
| D1 | 联网核验附录 B 的 10 条规范资料 | 当前环境无外网且提权审批通道故障（`code 2013`），描述规范以本机 SDK 源码为准 | 高 |
| D2 | `scripts/eval_tools.py` 路由评测（30–50 条自然语言 → 应选工具） | 工具数达 72，路由准确率是当前最大风险；需实测 ≥90% | 高 |
| D3 | `data` 字段级 `outputSchema` 细化 | 目前 `data` 为开放对象；可为高频工具补具体 TypedDict | 中 |
| D4 | 描述补充「组合建议」段 | 把常见链路写进工具描述，降低模型串台 | 中 |
| D5 | 描述长度提升到 600+ | 以实测路由准确率为准，避免无收益膨胀 | 低 |
| D6 | 提交与评审 | 快照 `scripts/dump_tools.py` 输出纳入版本管理，PR 附描述 diff | — |
