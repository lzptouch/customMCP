"""统一错误码与工具返回 envelope。

每个工具返回 {"ok": bool, "data": Any} 或 {"ok": False, "error": {...}}，
业务错误不抛异常，便于模型基于错误信息自我修正重试。

错误码语义（全站一致，写入工具描述的「输出结构」段）：

- INVALID_INPUT：参数非法/格式错/取值越界 —— 改参数后重试，不要原样重试
- UNSUPPORTED：该模式/单位/域名不被支持 —— 换工具或换策略
- NOT_FOUND：目标不存在（文件/域名/字段） —— 先确认存在再调用
- TOO_LARGE：超过体积/条数上限 —— 先用切块/过滤工具缩减输入
- INTERNAL：服务端/网络异常 —— 可原样重试不超过 2 次
"""

from __future__ import annotations

from typing import Any

from .schemas import ToolError, ToolResult


class ErrCode:
    INVALID_INPUT = "INVALID_INPUT"
    NOT_FOUND = "NOT_FOUND"
    UNSUPPORTED = "UNSUPPORTED"
    TOO_LARGE = "TOO_LARGE"
    INTERNAL = "INTERNAL"


def ok(data: Any) -> ToolResult:
    return {"ok": True, "data": data}


def fail(code: str, message: str, retryable: bool = False) -> ToolResult:
    error: ToolError = {"code": code, "message": message, "retryable": retryable}
    return {"ok": False, "error": error}
