"""统一错误码与工具返回 envelope。

每个工具返回 {"ok": bool, "data": Any} 或 {"ok": False, "error": {...}}，
业务错误不抛异常，便于模型基于错误信息自我修正重试。
"""

from __future__ import annotations

from typing import Any


class ErrCode:
    INVALID_INPUT = "INVALID_INPUT"
    NOT_FOUND = "NOT_FOUND"
    UNSUPPORTED = "UNSUPPORTED"
    TOO_LARGE = "TOO_LARGE"
    INTERNAL = "INTERNAL"


def ok(data: Any) -> dict:
    return {"ok": True, "data": data}


def fail(code: str, message: str, retryable: bool = False) -> dict:
    return {"ok": False, "error": {"code": code, "message": message, "retryable": retryable}}
