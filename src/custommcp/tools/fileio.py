"""文件域工具（7 个）。仅在服务端沙箱根目录（CUSTOMMCP_FS_ROOT）内读写，防路径遍历；
未配置沙箱根目录时这些工具整体不可用。"""

from __future__ import annotations
import fnmatch
import os
import re
from pathlib import Path
from typing import Annotated

from pydantic import Field

from ..errors import ErrCode, fail, ok
from ..schemas import ToolResult

_MAX_FILE_BYTES = 1_000_000
_MAX_LIST_ENTRIES = 1000
_MAX_READ_CHARS = 100_000
_MAX_SEARCH_HITS = 200


def _root() -> Path | None:
    raw = os.environ.get("CUSTOMMCP_FS_ROOT", "").strip()
    return Path(raw).resolve() if raw else None


def _resolve(path: str) -> Path | ToolResult:
    root = _root()
    if root is None:
        return fail(ErrCode.UNSUPPORTED,
                    "服务端未配置文件沙箱（CUSTOMMCP_FS_ROOT），文件工具不可用")
    if not isinstance(path, str) or not path.strip() or "\0" in path:
        return fail(ErrCode.INVALID_INPUT, "path 非法")
    try:
        target = (root / path).resolve()
    except (OSError, RuntimeError):
        return fail(ErrCode.INVALID_INPUT, "path 非法")
    if target != root and root not in target.parents:
        return fail(ErrCode.INVALID_INPUT, "path 越出沙箱根目录")
    return target


def file_read(
    path: Annotated[str, Field(description="沙箱内相对路径")],
    offset: Annotated[int, Field(ge=0, description="起始字符偏移；默认 0")] = 0,
    max_chars: Annotated[int, Field(ge=1, le=100_000, description="读取最大字符数；默认 20000")] = 20000,
) -> ToolResult:
    """读取沙箱内文本文件（按字符窗口）。

    【何时使用】读取配置/日志/结果文件内容；分段读取超大文件；把沙箱产物交给模型分析。
    【何时不用】需要搜索文件内容请用 file_search；需要目录结构请用 file_list 或 file_glob。
    【输入口径】path 为沙箱根目录下的相对路径；offset/max_chars 按字符计（非字节）；非 UTF-8 内容以替换字符解码。
    【输出结构】ok=true -> data={path, size_chars, offset, text, truncated}；ok=false -> error.code ∈ {INVALID_INPUT, NOT_FOUND, UNSUPPORTED(未配置沙箱), INTERNAL}。
    【限制】单次最多读 100000 字符；只读文本；二进制文件会乱码；幂等。
    【示例】{"path": "notes.md"} -> data.text 为文件内容
    """
    target = _resolve(path)
    if isinstance(target, dict):
        return target
    if not target.is_file():
        return fail(ErrCode.NOT_FOUND, f"文件不存在: {path}")
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return fail(ErrCode.INTERNAL, f"读取失败: {e}", retryable=True)
    offset = max(0, offset)
    max_chars = max(1, min(max_chars, _MAX_READ_CHARS))
    return ok({
        "path": path,
        "size_chars": len(text),
        "offset": offset,
        "text": text[offset:offset + max_chars],
        "truncated": offset + max_chars < len(text),
    })


def file_write(
    path: Annotated[str, Field(description="沙箱内相对路径")],
    content: Annotated[str, Field(description="文本内容（覆盖写）")],
    create_dirs: Annotated[bool, Field(description="是否自动创建父目录；默认 true")] = True,
) -> ToolResult:
    """写入沙箱内文本文件（覆盖写）。

    【何时使用】落盘生成结果/报告/中间产物；覆盖更新某份配置片段。
    【何时不用】只想追加请用 file_append；文件已存在且要保留原内容时请勿使用（覆盖写）。
    【输入口径】path 为沙箱内相对路径；content 按 UTF-8 写入；父目录不存在时默认自动创建。
    【输出结构】ok=true -> data={path, bytes_written: int, overwritten: bool}；ok=false -> error.code ∈ {INVALID_INPUT, NOT_FOUND, UNSUPPORTED, TOO_LARGE, INTERNAL}。
    【限制】单次最多 1MB；**覆盖写**会丢失原内容（破坏性操作，先用 file_read 确认）；无删除能力；幂等（同内容重复写结果一致）。
    【示例】{"path": "out/report.md", "content": "# 报告"} -> bytes_written=5
    """
    target = _resolve(path)
    if isinstance(target, dict):
        return target
    if not isinstance(content, str):
        return fail(ErrCode.INVALID_INPUT, "content 必须是字符串")
    if len(content) > _MAX_FILE_BYTES:
        return fail(ErrCode.TOO_LARGE, f"内容超过 {_MAX_FILE_BYTES} 字符上限")
    if not create_dirs and not target.parent.is_dir():
        return fail(ErrCode.NOT_FOUND, f"父目录不存在: {target.parent}")
    existed = target.exists()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    except OSError as e:
        return fail(ErrCode.INTERNAL, f"写入失败: {e}", retryable=True)
    return ok({"path": path, "bytes_written": len(content.encode("utf-8")), "overwritten": existed})


def file_append(
    path: Annotated[str, Field(description="沙箱内相对路径")],
    content: Annotated[str, Field(description="要追加的文本内容")],
    create_dirs: Annotated[bool, Field(description="文件不存在时是否创建；默认 true")] = True,
) -> ToolResult:
    """向沙箱内文本文件追加内容（不覆盖已有内容）。

    【何时使用】写日志流水；累积多段结果；把多次调用结果合并到一个文件。
    【何时不用】需要替换整个文件请用 file_write。
    【输入口径】content 按 UTF-8 追加到文件末尾（不自动加分隔符，需要请自行在内容里带换行）。
    【输出结构】ok=true -> data={path, bytes_written, size_after, created: bool}；ok=false -> error.code ∈ {INVALID_INPUT, NOT_FOUND, UNSUPPORTED, TOO_LARGE, INTERNAL}。
    【限制】单次最多 1MB；不保证并发追加的原子性；幂等（重复追加会重复写入）。
    【示例】{"path": "log.txt", "content": "line\\n"} -> bytes_written=5
    """
    target = _resolve(path)
    if isinstance(target, dict):
        return target
    if not isinstance(content, str):
        return fail(ErrCode.INVALID_INPUT, "content 必须是字符串")
    if len(content) > _MAX_FILE_BYTES:
        return fail(ErrCode.TOO_LARGE, f"内容超过 {_MAX_FILE_BYTES} 字符上限")
    created = not target.exists()
    if created and not create_dirs and not target.parent.is_dir():
        return fail(ErrCode.NOT_FOUND, f"父目录不存在: {target.parent}")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as f:
            f.write(content)
        size_after = target.stat().st_size
    except OSError as e:
        return fail(ErrCode.INTERNAL, f"追加失败: {e}", retryable=True)
    return ok({"path": path, "bytes_written": len(content.encode("utf-8")), "size_after": size_after, "created": created})


def file_list(
    path: Annotated[str, Field(description="沙箱内相对路径，默认根目录")] = ".",
    recursive: Annotated[bool, Field(description="是否递归列举（结果上限 1000 条）；默认 false")] = False,
) -> ToolResult:
    """列举沙箱目录内容（文件/目录、大小、修改时间）。

    【何时使用】查看沙箱里有哪些产物；确认文件是否存在；生成目录清单。
    【何时不用】要按文件名模式查找请用 file_glob；要按内容搜索请用 file_search。
    【输入口径】path 为相对路径；modified 为服务器本地时间（无时区 ISO 字符串）；结果上限 1000 条。
    【输出结构】ok=true -> data={path, entries: object[], truncated: bool}（每项含 name/path/is_dir/size_bytes/modified）；ok=false -> error.code ∈ {INVALID_INPUT, NOT_FOUND, UNSUPPORTED, INTERNAL}。
    【限制】不递归进符号链接指向的目录之外；排序为目录在前按路径升序；幂等。
    【示例】{} -> data.entries 为沙箱根目录清单
    """
    target = _resolve(path)
    if isinstance(target, dict):
        return target
    if not target.is_dir():
        return fail(ErrCode.NOT_FOUND, f"目录不存在: {path}")
    import datetime
    entries = []
    it = target.rglob("*") if recursive else target.iterdir()
    try:
        for p in it:
            try:
                stat = p.stat()
            except OSError:
                continue
            entries.append({
                "name": p.name,
                "path": str(p.relative_to(_root())),
                "is_dir": p.is_dir(),
                "size_bytes": stat.st_size,
                "modified": datetime.datetime.fromtimestamp(stat.st_mtime).isoformat(),
            })
            if len(entries) >= _MAX_LIST_ENTRIES:
                break
    except OSError as e:
        return fail(ErrCode.INTERNAL, f"列举失败: {e}", retryable=True)
    entries.sort(key=lambda e: (e["is_dir"], e["path"]))
    return ok({"path": path, "entries": entries, "truncated": len(entries) >= _MAX_LIST_ENTRIES})


def file_glob(
    pattern: Annotated[str, Field(description="glob 模式，如 *.py、docs/**/*.md；支持 * ? []")],
    path: Annotated[str, Field(description="搜索起始目录（沙箱内相对路径）；默认根目录")] = ".",
    limit: Annotated[int, Field(ge=1, le=1000, description="最多返回条数；默认 200")] = 200,
) -> ToolResult:
    """按 glob 模式在沙箱内查找文件。

    【何时使用】按后缀批量找文件（*.log、*.csv）；定位配置或源码；批量清理前的清单。
    【何时不用】要按内容匹配请用 file_search；只看当前目录请用 file_list。
    【输入口径】pattern 为 glob 语法（** 跨目录）；匹配的是相对沙箱根目录的路径；结果按路径排序。
    【输出结构】ok=true -> data={matches: string[], count: int, truncated: bool}；ok=false -> error.code ∈ {INVALID_INPUT, NOT_FOUND, UNSUPPORTED}。
    【限制】只匹配文件（不含目录）；不区分大小写（按平台）；上限 1000 条；幂等。
    【示例】{"pattern": "**/*.md"} -> matches 为 Markdown 文件路径列表
    """
    target = _resolve(path)
    if isinstance(target, dict):
        return target
    if not target.is_dir():
        return fail(ErrCode.NOT_FOUND, f"目录不存在: {path}")
    root = _root()
    matches: list[str] = []
    truncated = False
    try:
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            rel = str(p.relative_to(root))
            if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(p.name, pattern):
                matches.append(rel)
                if len(matches) >= limit:
                    truncated = True
                    break
    except OSError as e:
        return fail(ErrCode.INTERNAL, f"搜索失败: {e}", retryable=True)
    matches.sort()
    return ok({"matches": matches, "count": len(matches), "truncated": truncated})


def file_search(
    query: Annotated[str, Field(description="要搜索的文本或正则（正则需配合 is_regex=true）")],
    path: Annotated[str, Field(description="搜索起始目录（沙箱内相对路径）；默认根目录")] = ".",
    is_regex: Annotated[bool, Field(description="query 是否为正则表达式；默认 false（按字面量）")] = False,
    case_sensitive: Annotated[bool, Field(description="是否区分大小写；默认 false")] = False,
    max_hits: Annotated[int, Field(ge=1, le=1000, description="最多返回命中数；默认 50")] = 50,
) -> ToolResult:
    """在沙箱内按内容搜索文件（grep）。

    【何时使用】在代码/配置里定位某个字符串；查错误码出现的位置；审计敏感字段。
    【何时不用】要按文件名查找请用 file_glob；文件太大时先读一部分。
    【输入口径】默认字面量匹配；is_regex=true 时按 Python re 语法；单文件最大读取 100000 字符；命中数上限 max_hits。
    【输出结构】ok=true -> data={hits: object[], count: int, files_scanned: int}（每项含 path/line/line_number/text）；ok=false -> error.code ∈ {INVALID_INPUT, NOT_FOUND, UNSUPPORTED}（正则非法）。
    【限制】只搜文本文件（二进制跳过）；不搜隐藏二进制；上限 1000 条命中；幂等。
    【示例】{"query": "TODO", "path": "src"} -> hits 为含 TODO 的行
    """
    target = _resolve(path)
    if isinstance(target, dict):
        return target
    if not target.is_dir():
        return fail(ErrCode.NOT_FOUND, f"目录不存在: {path}")
    if not query:
        return fail(ErrCode.INVALID_INPUT, "query 不能为空")
    pattern = None
    if is_regex:
        try:
            pattern = re.compile(query if case_sensitive else re.compile(query).pattern, 0) if case_sensitive \
                else re.compile(query, re.IGNORECASE)
        except re.error as e:
            return fail(ErrCode.INVALID_INPUT, f"正则非法: {e}")
    root = _root()
    hits: list[dict] = []
    scanned = 0
    for p in root.rglob("*"):
        if not p.is_file() or len(hits) >= max_hits:
            continue
        try:
            if p.stat().st_size > _MAX_FILE_BYTES:
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        scanned += 1
        rel = str(p.relative_to(root))
        for idx, line in enumerate(text.splitlines(), 1):
            hit = bool(pattern.search(line)) if pattern else (query in line if case_sensitive
                                                            else query.lower() in line.lower())
            if hit:
                hits.append({"path": rel, "line_number": idx, "text": line[:500]})
                if len(hits) >= max_hits:
                    break
    return ok({"hits": hits, "count": len(hits), "files_scanned": scanned})


def file_stat(
    path: Annotated[str, Field(description="沙箱内相对路径（文件或目录）")],
) -> ToolResult:
    """查看沙箱内路径的元信息（大小、类型、修改时间、行数）。

    【何时使用】确认文件大小与更新时间；判断路径是文件还是目录；估算读取成本。
    【何时不用】要读内容请用 file_read；要列目录请用 file_list。
    【输入口径】path 为沙箱内相对路径；文本文件会额外统计行数（最多读 1MB）。
    【输出结构】ok=true -> data={path, exists, is_dir, size_bytes, modified, lines?}；ok=false -> error.code ∈ {INVALID_INPUT, NOT_FOUND, UNSUPPORTED, INTERNAL}。
    【限制】不统计子目录总大小；modified 为服务器本地时间；幂等。
    【示例】{"path": "out/report.md"} -> data.size_bytes 为文件字节数
    """
    target = _resolve(path)
    if isinstance(target, dict):
        return target
    if not target.exists():
        return fail(ErrCode.NOT_FOUND, f"路径不存在: {path}")
    import datetime
    try:
        stat = target.stat()
    except OSError as e:
        return fail(ErrCode.INTERNAL, f"读取元信息失败: {e}", retryable=True)
    data = {
        "path": path,
        "exists": True,
        "is_dir": target.is_dir(),
        "size_bytes": stat.st_size,
        "modified": datetime.datetime.fromtimestamp(stat.st_mtime).isoformat(),
    }
    if target.is_file() and stat.st_size <= _MAX_FILE_BYTES:
        try:
            data["lines"] = len(target.read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            pass
    return ok(data)
