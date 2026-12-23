"""计算与逻辑域工具（P1）。安全表达式求值（AST 白名单，非 eval）与单位换算。"""

from __future__ import annotations

import ast
import math
import operator

from ..errors import ErrCode, fail, ok

_MAX_EXPR_CHARS = 10_000

_ALLOWED_BIN_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod, ast.Pow: operator.pow,
}
_ALLOWED_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_ALLOWED_FUNCS = {
    "abs": abs, "min": min, "max": max, "round": round,
    "sqrt": math.sqrt, "log": math.log, "log2": math.log2, "log10": math.log10,
    "exp": math.exp, "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "floor": math.floor, "ceil": math.ceil,
}
_ALLOWED_CONSTS = {"pi": math.pi, "e": math.e, "tau": math.tau}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BIN_OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ValueError("指数过大")
        return _ALLOWED_BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARY_OPS:
        return _ALLOWED_UNARY_OPS[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.Name) and node.id in _ALLOWED_CONSTS:
        return _ALLOWED_CONSTS[node.id]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id in _ALLOWED_FUNCS and not node.keywords:
        args = [_eval(a) for a in node.args]
        return _ALLOWED_FUNCS[node.func.id](*args)
    raise ValueError(f"不支持的表达式元素: {type(node).__name__}")


def calc_eval(expression: str) -> dict:
    """安全计算数学表达式。支持 + - * / // % **、括号、函数（abs/min/max/round/sqrt/log/exp/sin/cos/floor/ceil 等）与常量（pi/e/tau）。

    Args:
        expression: 数学表达式，如 (3 + 4) * sqrt(16)。
    """
    if not isinstance(expression, str) or not expression.strip():
        return fail(ErrCode.INVALID_INPUT, "expression 不能为空")
    if len(expression) > _MAX_EXPR_CHARS:
        return fail(ErrCode.TOO_LARGE, f"表达式超过 {_MAX_EXPR_CHARS} 字符上限")
    try:
        tree = ast.parse(expression, mode="eval")
        value = _eval(tree)
    except (SyntaxError, ValueError, TypeError, ZeroDivisionError, OverflowError) as e:
        return fail(ErrCode.INVALID_INPUT, f"表达式非法或无法求值: {e}", retryable=False)
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return fail(ErrCode.INVALID_INPUT, "结果为 NaN 或无穷", retryable=False)
    return ok({"expression": expression, "result": value})


_UNITS = {
    "length": {"mm": 0.001, "cm": 0.01, "m": 1.0, "km": 1000.0,
               "in": 0.0254, "ft": 0.3048, "yd": 0.9144, "mi": 1609.344},
    "weight": {"mg": 0.001, "g": 1.0, "kg": 1000.0, "t": 1_000_000.0,
               "oz": 28.349523125, "lb": 453.59237},
    "storage": {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3,
                "TB": 1024**4, "PB": 1024**5},
}


def unit_convert(value: float, from_unit: str, to_unit: str) -> dict:
    """单位换算。类别自动识别：length（mm/cm/m/km/in/ft/yd/mi）、weight（mg/g/kg/t/oz/lb）、storage（B/KB/MB/GB/TB/PB，按 1024）；temperature 单独规则（C/F/K）。

    Args:
        value: 待换算数值。
        from_unit: 源单位（大小写不敏感）。
        to_unit: 目标单位。
    """
    try:
        v = float(value)
    except (TypeError, ValueError):
        return fail(ErrCode.INVALID_INPUT, "value 必须是数值")

    fu, tu = from_unit.strip().upper(), to_unit.strip().upper()

    def temp_to_c(x: float, u: str) -> float:
        if u == "C":
            return x
        if u == "F":
            return (x - 32) * 5 / 9
        if u in {"K", "KELVIN"}:
            return x - 273.15
        raise KeyError(u)

    def temp_from_c(x: float, u: str) -> float:
        if u == "C":
            return x
        if u == "F":
            return x * 9 / 5 + 32
        if u in {"K", "KELVIN"}:
            return x + 273.15
        raise KeyError(u)

    try:
        if fu in {"C", "F", "K", "KELVIN"} and tu in {"C", "F", "K", "KELVIN"}:
            result = temp_from_c(temp_to_c(v, fu), tu)
            category = "temperature"
        else:
            category = None
            for cat, table in _UNITS.items():
                upper = {k.upper(): v for k, v in table.items()}
                if fu in upper and tu in upper:
                    category = cat
                    result = v * upper[fu] / upper[tu]
                    break
            if category is None:
                return fail(ErrCode.UNSUPPORTED,
                            f"无法换算 {from_unit} → {to_unit}；单位必须在同一类别内")
    except (KeyError, OverflowError):
        return fail(ErrCode.INVALID_INPUT, f"无法换算 {from_unit} → {to_unit}")

    return ok({"value": v, "from_unit": from_unit, "to_unit": to_unit,
               "result": result, "category": category})
