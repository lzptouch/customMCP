"""导出 tools/list 与 prompts/list 快照（用于评审时查看描述变更）。

用法：
    uv run python scripts/dump_tools.py > tools_snapshot.json
    uv run python scripts/dump_tools.py --out $BB_THREAD_STORAGE/tools.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from custommcp.server import build_server  # noqa: E402


async def _dump() -> dict:
    server = build_server()
    tools = await server.list_tools()
    prompts = await server.list_prompts()
    return {
        "tools": [
            {
                "name": t.name,
                "title": t.annotations.title if t.annotations else None,
                "description": t.description,
                "inputSchema": t.input_schema,
                "outputSchema": t.output_schema,
                "annotations": t.annotations.model_dump(by_alias=True, exclude_none=True) if t.annotations else None,
            }
            for t in tools
        ],
        "prompts": [
            {"name": p.name, "description": p.description,
             "arguments": [a.model_dump() for a in (p.arguments or [])]}
            for p in prompts
        ],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="dump MCP tools/prompts snapshot")
    ap.add_argument("--out", default="-", help="输出文件，- 表示 stdout")
    args = ap.parse_args()
    data = json.dumps(asyncio.run(_dump()), ensure_ascii=False, indent=2)
    if args.out == "-":
        print(data)
    else:
        Path(args.out).write_text(data, encoding="utf-8")


if __name__ == "__main__":
    main()
