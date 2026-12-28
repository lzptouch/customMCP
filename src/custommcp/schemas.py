"""工具输出契约（TypedDict）。

每个工具的返回注解使用 `ToolResult`，SDK 会据此在 `tools/list` 中发布 `outputSchema`,
模型可对返回结构做字段级校验。结构与既有 envelope 完全一致：

    {"ok": True,  "data": {...}}
    {"ok": False, "error": {"code": ..., "message": ..., "retryable": ...}}

注意：必须使用**非泛型** TypedDict——实测泛型 `ToolResult[T]` 会被 SDK 判定为
unwrapped generic，退化成 `{"result": {...}}` 包装，破坏 envelope 形状。
"""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict


class ToolError(TypedDict):
    """错误分支。`code` 取值见 `errors.ErrCode`，`retryable` 表示能否原样重试。"""

    code: str
    message: str
    retryable: bool


class ToolResult(TypedDict):
    """统一返回信封：成功时给 `data`，失败时给 `error`。"""

    ok: bool
    data: NotRequired[dict[str, Any]]
    error: NotRequired[ToolError]
