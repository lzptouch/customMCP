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

# (函数, 权限标签) ；read=只读幂等，write=沙箱内写，external=出网
TOOLS = [
    # 文本处理域（P0）
    (text.text_truncate, "read"),
    (text.text_split, "read"),
    (text.text_normalize, "read"),
    (text.text_diff, "read"),
    (text.text_count, "read"),
    # 时间日期域（P0）
    (time_utils.time_now, "read"),
    (time_utils.time_convert, "read"),
    (time_utils.time_format, "read"),
    (time_utils.time_add_days, "read"),
    # 编码转换域（P0）
    (codec.codec_convert, "read"),
    (codec.hash_compute, "read"),
    (codec.json_schema_validate, "read"),
    # 数据格式域（P1）
    (data_format.data_csv_preview, "read"),
    (data_format.data_format_convert, "read"),
    (data_format.markdown_table_render, "read"),
    # 计算与逻辑域（P1）
    (calc.calc_eval, "read"),
    (calc.unit_convert, "read"),
    # 网络域（P1，external）
    (network.fetch_url, "external"),
    (network.dns_lookup, "external"),
    # 文件域（P1，沙箱）
    (fileio.file_read, "read"),
    (fileio.file_write, "write"),
    (fileio.file_list, "read"),
    # 代码辅助域（P2）
    (code_assist.regex_test, "read"),
    (code_assist.cron_parse, "read"),
    (code_assist.uuid_generate, "read"),
    (code_assist.lorem_generate, "read"),
]

_PROMPT_META: dict[str, PromptTemplate] = {}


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
        instructions=(
            "CustomMCP 提供与业务无关的通用工具（文本/时间/编码转换等）"
            "与多场景提示词模板。工具均为只读、幂等；提示词由用户显式选用。"
        ),
    )

    for fn, permission in TOOLS:
        server.tool(name=fn.__name__, description=None, annotations={
            "title": fn.__name__,
            "readOnlyHint": permission in {"read"},
            "destructiveHint": False,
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
