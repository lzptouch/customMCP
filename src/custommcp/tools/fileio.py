"""文件域工具（P1）。仅在服务端沙箱根目录（CUSTOMMCP_FS_ROOT）内读写，防路径遍历；
未配置沙箱根目录时这三个工具整体不可用。"""

from __future__ import annotations

import os
from pathlib import Path

from ..errors import ErrCode, fail, ok

_MAX_FILE_BYTES = 1_000_000
_MAX_LIST_ENTRIES = 1000

# 文件内容的 envelope 上限，防止把超大文件灌进上下文
_MAX_READ_CHARS = 100_000


def _root() -> Path | None:
    raw = os.environ.get("CUSTOMMCP_FS_ROOT", "").strip()
    return Path(raw).resolve() if raw else None


def _resolve(path: str) -> Path | dict:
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


def file_read(path: str, offset: int = 0, max_chars: int = 20_000) -> dict:
    """读取沙箱内文本文件（按字符窗口）。

    Args:
        path: 沙箱内相对路径。
        offset: 起始字符偏移。
        max_chars: 读取最大字符数（上限 100000）。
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


def file_write(path: str, content: str, create_dirs: bool = True) -> dict:
    """写入沙箱内文本文件（覆盖写），有大小上限。

    Args:
        path: 沙箱内相对路径。
        content: 文本内容。
        create_dirs: 是否自动创建父目录。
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
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    except OSError as e:
        return fail(ErrCode.INTERNAL, f"写入失败: {e}", retryable=True)
    return ok({"path": path, "bytes_written": len(content.encode("utf-8"))})


def file_list(path: str = ".", recursive: bool = False) -> dict:
    """列举沙箱目录内容（文件/目录、大小、修改时间）。

    Args:
        path: 沙箱内相对路径，默认根目录。
        recursive: 是否递归列举（结果上限 1000 条）。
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
