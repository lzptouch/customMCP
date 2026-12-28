"""CustomMCP 服务装配入口。

用法：
    uv run python -m custommcp.server                              # stdio（本地调试）
    uv run python -m custommcp.server --transport streamable-http --host 127.0.0.1 --port 8607
    CUSTOMMCP_API_TOKEN=<token> uv run python -m custommcp.server --transport streamable-http ...

鉴权：无多租户，一个连接地址 + 访问令牌（--api-token 或环境变量 CUSTOMMCP_API_TOKEN，
多个令牌用逗号分隔）。不配置令牌则完全不校验（仅限本地调试）。
"""

from __future__ import annotations

import argparse
import inspect
import logging
import os

from mcp.server import MCPServer

from . import __version__
from .auth import build_auth
from .prompts import PromptTemplate, load_prompts, render_prompt
from .tools import calc, code_assist, codec, data_format, fileio, network, text, time_utils

logger = logging.getLogger("custommcp")

# (函数, 权限标签, 中文标题)
# 权限标签：read=只读幂等，write=沙箱内写（可能覆盖），external=出网
TOOLS = [
    # 文本处理域（12）
    (text.text_truncate, "read", "文本截断"),
    (text.text_split, "read", "文本切块"),
    (text.text_normalize, "read", "文本规范化"),
    (text.text_diff, "read", "文本差异"),
    (text.text_count, "read", "文本统计"),
    (text.text_regex_replace, "read", "正则替换"),
    (text.text_unique_sort, "read", "去重排序"),
    (text.text_case_convert, "read", "命名风格转换"),
    (text.text_wrap, "read", "按宽度换行"),
    (text.text_redact, "read", "敏感信息脱敏"),
    (text.text_similarity, "read", "文本相似度"),
    (text.text_markdown_lint, "read", "Markdown 结构检查"),
    # 时间日期域（9）
    (time_utils.time_now, "read", "当前时间"),
    (time_utils.time_convert, "read", "时区换算"),
    (time_utils.time_format, "read", "时间格式化"),
    (time_utils.time_add_days, "read", "自然日推算"),
    (time_utils.time_parse, "read", "日期解析"),
    (time_utils.time_business_days, "read", "工作日推算"),
    (time_utils.time_duration, "read", "时长格式化"),
    (time_utils.time_date_info, "read", "日期属性"),
    (time_utils.time_diff, "read", "时间间隔"),
    # 编码与校验域（8）
    (codec.codec_convert, "read", "编解码转换"),
    (codec.hash_compute, "read", "摘要计算"),
    (codec.json_schema_validate, "read", "JSON Schema 校验"),
    (codec.codec_base32, "read", "Base32 编解码"),
    (codec.codec_jwt_decode, "read", "JWT 解析"),
    (codec.codec_url_build, "read", "URL 拼装"),
    (codec.codec_url_parse, "read", "URL 解析"),
    (codec.codec_unicode_escape, "read", "Unicode 转义"),
    # 数据结构域（11）
    (data_format.data_csv_preview, "read", "CSV 结构探测"),
    (data_format.data_format_convert, "read", "格式互转"),
    (data_format.markdown_table_render, "read", "Markdown 表格渲染"),
    (data_format.data_json_query, "read", "JSON 路径查询"),
    (data_format.data_json_diff, "read", "JSON 结构差异"),
    (data_format.data_table_ops, "read", "表格筛选聚合"),
    (data_format.data_xml_parse, "read", "XML 解析"),
    (data_format.data_toml_parse, "read", "TOML 解析"),
    (data_format.data_ini_parse, "read", "INI 解析"),
    (data_format.data_chart_spec, "read", "图表规格生成"),
    (data_format.data_flatten, "read", "JSON 拍平"),
    # 计算与换算域（10）
    (calc.calc_eval, "read", "安全表达式计算"),
    (calc.unit_convert, "read", "单位换算"),
    (calc.calc_statistics, "read", "描述统计"),
    (calc.calc_percent_change, "read", "百分比变化"),
    (calc.calc_number_format, "read", "数值格式化"),
    (calc.calc_ratio, "read", "比值计算"),
    (calc.calc_compound_interest, "read", "复利计算"),
    (calc.calc_weighted_average, "read", "加权平均"),
    (calc.calc_gcd_lcm, "read", "最大公约数/最小公倍数"),
    (calc.calc_round_to, "read", "按步长取整"),
    # 网络域（5，external）
    (network.fetch_url, "external", "网页正文抓取"),
    (network.dns_lookup, "external", "DNS 解析"),
    (network.http_request, "external", "只读 HTTP 请求"),
    (network.http_status_lookup, "read", "HTTP 状态码释义"),
    (network.http_link_check, "external", "链接可达性检查"),
    # 文件域（7，沙箱）
    (fileio.file_read, "read", "文件读取"),
    (fileio.file_write, "write", "文件写入（覆盖）"),
    (fileio.file_append, "write", "文件追加"),
    (fileio.file_list, "read", "目录列举"),
    (fileio.file_glob, "read", "文件模式查找"),
    (fileio.file_search, "read", "文件内容搜索"),
    (fileio.file_stat, "read", "文件元信息"),
    # 代码辅助域（10）
    (code_assist.regex_test, "read", "正则测试"),
    (code_assist.cron_parse, "read", "Cron 解读"),
    (code_assist.uuid_generate, "read", "UUID 生成"),
    (code_assist.lorem_generate, "read", "占位文本生成"),
    (code_assist.code_semver, "read", "语义化版本比较"),
    (code_assist.code_stacktrace_parse, "read", "堆栈解析"),
    (code_assist.code_diff_stat, "read", "变更规模统计"),
    (code_assist.code_sql_format, "read", "SQL 格式化"),
    (code_assist.code_json_format, "read", "JSON 格式化"),
    (code_assist.code_toc, "read", "Markdown 目录生成"),
]

_PROMPT_META: dict[str, PromptTemplate] = {}

_INSTRUCTIONS = """CustomMCP 是与业务无关的通用工具集（72 个工具）+ 多场景提示词模板（47 条），供所有 agent 复用。

【域索引】先定位域再选工具：
- 文本 text_*：截断/切块/规范化/diff/统计/正则替换/去重排序/命名风格/换行/脱敏/相似度/Markdown 检查
- 时间 time_*：当前时间/时区换算/格式化/自然日与工作日推算/日期解析/时长/日期属性/间隔
- 编码 codec_*：base64+base64url+hex+url+punycode/base32、摘要、JSON Schema 校验、JWT 解析、URL 拼装与解析、Unicode 转义
- 数据 data_*：CSV 探测、JSON/YAML/CSV 互转、Markdown 表格、JSON 路径查询、JSON 结构差异、表格筛选聚合、XML/TOML/INI 解析、图表规格、JSON 拍平
- 计算 calc_*/unit_convert：安全表达式、单位换算、描述统计、百分比变化、数值格式化、比值、复利、加权平均、公倍数、取整
- 网络 fetch_url/dns_lookup/http_*/http_link_check：网页正文、只读 HTTP 请求、DNS、状态码释义、链接检查
- 文件 file_*：沙箱内读写、目录列举、glob 查找、内容搜索、元信息
- 代码 regex_test/cron_parse/uuid_generate/lorem_generate/code_*：正则、cron、UUID、占位文本、版本比较、堆栈解析、diff 统计、SQL/JSON 格式化、目录生成

【三条常用链路】
1. 表格分析：data_csv_preview（看结构）-> data_table_ops（筛选/分组）-> markdown_table_render 或 data_chart_spec（出表/出图）
2. 长文处理：text_normalize -> text_split -> 分块处理 -> text_count 或 text_similarity（统计/查重）
3. 外部信息：http_request / fetch_url（取内容）-> text_truncate（裁剪）-> 在回答中标注引用来源

【硬约束】
- 所有工具返回 {ok:true,data} 或 {ok:false,error:{code,message,retryable}}；error.code 语义：INVALID_INPUT 改参数、UNSUPPORTED 换工具、NOT_FOUND 先确认存在、TOO_LARGE 先切分、INTERNAL 可重试不超过 2 次。
- 文件工具只在服务端沙箱目录（CUSTOMMCP_FS_ROOT）内可用，未配置时返回 UNSUPPORTED；file_write 是覆盖写，破坏性操作请先 file_read 确认。
- 出网工具受 CUSTOMMCP_FETCH_ALLOWLIST 白名单限制；只支持 GET/HEAD，不发送请求体。
- 输入都有长度/条数上限，先用切块或过滤工具缩小范围再调用。
- 需要精确数值时用 calc_* 或 data_table_ops，不要心算；需要改写文案时用 prompts（prompts/list 可查）。
"""


def _make_prompt_fn(p: PromptTemplate):
    """按 YAML 声明的参数动态生成签名正确的 prompt 函数（exec 生成，lint 已把关）。"""
    arg_names = [a.name for a in p.arguments]
    params = ", ".join(f"{n}: str = ''" for n in arg_names)
    src = (
        f"def _prompt_fn({params}):\n"
        f"    return _render({p.name!r}, dict(locals()))\n"
    )
    ns = {"_render": _render_by_name}
    exec(src, ns)
    fn = ns["_prompt_fn"]
    fn.__doc__ = p.description or f"提示词模板 {p.name}"
    fn.__signature__ = inspect.Signature(
        parameters=[
            inspect.Parameter(n, inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=str)
            for n in arg_names
        ]
    )
    return fn


def _render_by_name(name: str, kwargs: dict) -> str:
    p = _PROMPT_META[name]
    return render_prompt(p, **kwargs)


def build_server(api_token: str | None = None, base_url: str = "http://127.0.0.1:8607") -> MCPServer:
    auth_settings, token_verifier = build_auth(api_token, base_url)
    server = MCPServer(
        name="custommcp",
        title="CustomMCP 通用工具与提示词服务",
        version=__version__,
        auth=auth_settings,
        token_verifier=token_verifier,
        instructions=_INSTRUCTIONS,
    )

    for fn, permission, title in TOOLS:
        server.tool(name=fn.__name__, title=title, annotations={
            "title": title,
            "readOnlyHint": permission == "read",
            "destructiveHint": permission == "write",
            "idempotentHint": permission != "write",
            "openWorldHint": permission == "external",
        })(fn)

    for p in load_prompts():
        _PROMPT_META[p.name] = p
        server.prompt(name=p.name, description=p.description)(_make_prompt_fn(p))

    logger.info("registered %d tools, %d prompts", len(TOOLS), len(_PROMPT_META))
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="CustomMCP server")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8607)
    parser.add_argument("--path", default="/mcp")
    parser.add_argument("--log-level", default="INFO")
    parser.add_argument(
        "--api-token",
        default=os.environ.get("CUSTOMMCP_API_TOKEN"),
        help="访问令牌（可多枚，逗号分隔）；也可用环境变量 CUSTOMMCP_API_TOKEN。缺省不校验。",
    )
    args = parser.parse_args()

    logging.basicConfig(level=getattr(logging, args.log_level))
    base_url = f"http://{args.host}:{args.port}{args.path}"
    server = build_server(api_token=args.api_token, base_url=base_url)

    if args.transport == "stdio":
        server.run(transport="stdio")
    else:
        server.run(
            transport="streamable-http",
            host=args.host,
            port=args.port,
            streamable_http_path=args.path,
            stateless_http=True,
        )


if __name__ == "__main__":
    main()
