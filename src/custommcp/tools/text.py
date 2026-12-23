"""文本处理域工具（P0）。

所有工具纯函数、幂等、无外部副作用；输入长度设上限防止撑爆上下文。
"""

from __future__ import annotations

import difflib
import re

from ..errors import ErrCode, fail, ok

_MAX_INPUT_CHARS = 200_000
_MAX_OUTPUT_CHARS = 50_000


def _check_input(text: str) -> dict | None:
    if not isinstance(text, str):
        return fail(ErrCode.INVALID_INPUT, "text 必须是字符串")
    if len(text) > _MAX_INPUT_CHARS:
        return fail(ErrCode.TOO_LARGE, f"输入超过 {_MAX_INPUT_CHARS} 字符上限")
    return None


def _clip_output(text: str) -> str:
    if len(text) > _MAX_OUTPUT_CHARS:
        return text[:_MAX_OUTPUT_CHARS] + f"\n...[已截断，原长 {len(text)} 字符]"
    return text


def text_truncate(text: str, max_chars: int = 2000, suffix: str = "…") -> dict:
    """按字符截断文本，超长时附加省略后缀。

    Args:
        text: 待截断文本。
        max_chars: 保留的最大字符数（不含后缀）。
        suffix: 截断后附加的后缀。
    """
    err = _check_input(text)
    if err:
        return err
    if max_chars < 0:
        return fail(ErrCode.INVALID_INPUT, "max_chars 不能为负")
    if len(text) <= max_chars:
        return ok({"text": text, "truncated": False, "original_chars": len(text)})
    return ok({"text": text[:max_chars] + suffix, "truncated": True, "original_chars": len(text)})


def text_split(text: str, mode: str = "length", size: int = 2000, pattern: str | None = None) -> dict:
    """长文本切块。mode=length 固定长度切块；mode=paragraph 按空行切块；mode=regex 按正则切块。

    Args:
        text: 待切块文本。
        mode: length | paragraph | regex。
        size: length 模式下的块大小（字符）。
        pattern: regex 模式下的分隔正则。
    """
    err = _check_input(text)
    if err:
        return err
    if mode == "length":
        if size <= 0:
            return fail(ErrCode.INVALID_INPUT, "size 必须为正整数")
        chunks = [text[i : i + size] for i in range(0, len(text), size)]
    elif mode == "paragraph":
        chunks = [c.strip() for c in re.split(r"\n\s*\n", text) if c.strip()]
    elif mode == "regex":
        if not pattern:
            return fail(ErrCode.INVALID_INPUT, "regex 模式必须提供 pattern")
        try:
            chunks = [c for c in re.split(pattern, text) if c]
        except re.error as e:
            return fail(ErrCode.INVALID_INPUT, f"正则非法: {e}")
    else:
        return fail(ErrCode.UNSUPPORTED, f"不支持的 mode: {mode}", retryable=False)
    return ok({"chunks": chunks, "count": len(chunks)})


def text_normalize(text: str, full_width: bool = True, whitespace: bool = True, line_endings: bool = True) -> dict:
    """文本规范化：全角转半角、压缩连续空白、统一换行为 \\n。

    Args:
        text: 待处理文本。
        full_width: 是否做全角→半角转换（字母/数字/常见标点）。
        whitespace: 是否压缩连续空白字符为单个空格。
        line_endings: 是否统一 CRLF/CR 为 LF。
    """
    err = _check_input(text)
    if err:
        return err
    out = text
    if line_endings:
        out = out.replace("\r\n", "\n").replace("\r", "\n")
    if whitespace:
        out = re.sub(r"[ \t\f\v]+", " ", out)
        out = re.sub(r" *\n *", "\n", out)
    if full_width:
        table = {0x3000: 0x20}
        for i in range(0xFF01, 0xFF5F):
            table[i] = i - 0xFEE0
        out = out.translate(table)
    return ok({"text": _clip_output(out), "original_chars": len(text)})


def text_diff(text_a: str, text_b: str, context_lines: int = 3) -> dict:
    """两段文本 unified diff。

    Args:
        text_a: 原文。
        text_b: 修改后文本。
        context_lines: 上下文行数。
    """
    for t in (text_a, text_b):
        err = _check_input(t)
        if err:
            return err
    if context_lines < 0:
        return fail(ErrCode.INVALID_INPUT, "context_lines 不能为负")
    diff = difflib.unified_diff(
        text_a.splitlines(), text_b.splitlines(),
        fromfile="a", tofile="b", lineterm="", n=context_lines,
    )
    return ok({"diff": _clip_output("\n".join(diff))})


def text_count(text: str) -> dict:
    """统计字符数、行数、非空白词元数（中英文按字符/词切分）。

    Args:
        text: 待统计文本。
    """
    err = _check_input(text)
    if err:
        return err
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    words = len(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", text))
    return ok({
        "chars": len(text),
        "lines": text.count("\n") + (1 if text else 0),
        "non_whitespace_chars": len(re.sub(r"\s", "", text)),
        "cjk_chars": cjk,
        "word_tokens": words,
    })
