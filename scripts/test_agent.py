#!/usr/bin/env python3
"""简单测试 agent：连接 CustomMCP，用 LLM 的 function calling 驱动工具调用。

用法：
    uv run python scripts/test_agent.py --query "现在是纽约时间几点？顺便把 hello world 做 base64 编码"
    uv run python scripts/test_agent.py --provider kimi --query "..."
    uv run python scripts/test_agent.py            # 交互模式（输入 exit 退出）

大模型 key 从配置文件读取（默认 /Users/lizhipeng/workspace/配置文件.txt），
格式：厂商名单独一行，下一行为 token。配置文件不进仓库。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

DEFAULT_CONFIG = Path("/Users/lizhipeng/workspace/配置文件.txt")

PROVIDERS = {
    "minimax": {
        "base_url": "https://api.minimax.chat/v1",
        "model": "MiniMax-M3.1-Flash-Preview",
    },
    "kimi": {
        "base_url": "https://api.kimi.com/coding/v1",
        "model": "kimi-for-coding",
    },
}

SYSTEM_PROMPT = (
    "你是一个接入了 CustomMCP 工具的助手。需要文本处理、时间换算、编码转换、"
    "摘要校验等通用操作时，优先调用工具完成；回答使用中文，简洁准确。"
)


def load_api_key(config_path: Path, provider: str) -> str:
    lines = [l.strip() for l in config_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    for i, line in enumerate(lines):
        if line.rstrip(":") == provider and i + 1 < len(lines):
            return lines[i + 1]
    raise SystemExit(f"配置文件 {config_path} 中未找到 {provider} 的 token")


def mcp_result_to_text(result) -> str:
    parts = []
    for block in result.content:
        text = getattr(block, "text", None)
        if text is not None:
            parts.append(text)
        else:
            parts.append(json.dumps(block.model_dump(), ensure_ascii=False, default=str))
    if result.is_error:
        return json.dumps({"mcp_error": True, "detail": "\n".join(parts)}, ensure_ascii=False)
    return "\n".join(parts)


async def run_turns(session, client, model: str, user_text: str, max_rounds: int = 8) -> str:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_text},
    ]
    for _ in range(max_rounds):
        resp = client.chat.completions.create(model=model, messages=messages, tools=_TOOLS_CACHE)
        choice = resp.choices[0]
        messages.append(choice.message)
        if choice.finish_reason == "tool_calls" and choice.message.tool_calls:
            for call in choice.message.tool_calls:
                args = json.loads(call.function.arguments or "{}")
                print(f"  [tool] {call.function.name}({json.dumps(args, ensure_ascii=False)[:160]})")
                result = await session.call_tool(call.function.name, args)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": mcp_result_to_text(result),
                })
            continue
        return choice.message.content or ""
    return "（超过最大工具调用轮数，未完成）"


_TOOLS_CACHE = None  # 每进程构建一次


async def main() -> None:
    parser = argparse.ArgumentParser(description="CustomMCP 测试 agent")
    parser.add_argument("--url", default="http://127.0.0.1:8607/mcp")
    parser.add_argument("--api-token", default=os.environ.get("CUSTOMMCP_API_TOKEN"),
                        help="访问令牌（与服务端 CUSTOMMCP_API_TOKEN 对应），缺省不携带")
    parser.add_argument("--provider", choices=list(PROVIDERS), default="minimax")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--query", help="单条问题（缺省进入交互模式）")
    args = parser.parse_args()

    from openai import OpenAI
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    key = load_api_key(args.config, args.provider)
    cfg = PROVIDERS[args.provider]
    client = OpenAI(base_url=cfg["base_url"], api_key=key, timeout=60)

    http_client = None
    if args.api_token:
        import httpx2 as httpx
        http_client = httpx.AsyncClient(
            headers={"Authorization": f"Bearer {args.api_token}"}, timeout=60
        )

    global _TOOLS_CACHE
    async with streamable_http_client(args.url, http_client=http_client) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools_result = await session.list_tools()
            prompts_result = await session.list_prompts()
            _TOOLS_CACHE = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description or "",
                        "parameters": t.input_schema,
                    },
                }
                for t in tools_result.tools
            ]
            print(f"已连接 CustomMCP：{len(tools_result.tools)} 个工具，{len(prompts_result.prompts)} 条提示词")
            print("提示词场景：" + "、".join(p.name for p in prompts_result.prompts))

            def ask(query: str) -> None:
                answer = asyncio.get_event_loop().run_until_complete(
                    run_turns(session, client, cfg["model"], query)
                )
                print(f"\nAgent：{answer}\n")

            if args.query:
                answer = await run_turns(session, client, cfg["model"], args.query)
                print(f"\nAgent：{answer}\n")
                return
            print("进入交互模式（exit 退出）：")
            while True:
                try:
                    query = input("你：").strip()
                except (EOFError, KeyboardInterrupt):
                    break
                if not query or query in {"exit", "quit"}:
                    break
                await run_turns(session, client, cfg["model"], query)


if __name__ == "__main__":
    if sys.version_info < (3, 10):
        raise SystemExit("需要 Python 3.10+")
    asyncio.run(main())
