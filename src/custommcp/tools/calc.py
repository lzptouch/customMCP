"""计算与换算域工具（10 个）。安全表达式求值（AST 白名单，非 eval）与单位/统计换算。"""

from __future__ import annotations
import ast
import math
import operator
from typing import Annotated, Literal

from pydantic import Field

from ..errors import ErrCode, fail, ok
from ..schemas import ToolResult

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


def calc_eval(
    expression: Annotated[str, Field(description="数学表达式，如 (3 + 4) * sqrt(16)；上限 10000 字符")],
) -> ToolResult:
    """安全计算数学表达式（AST 白名单，不使用 eval）。

    【何时使用】模型需要精确算式（折扣、利息、增长率、容量换算）而不该心算；批量公式求值。
    【何时不用】需要字符串/日期处理请用其它域工具；复杂统计请用 calc_statistics。
    【输入口径】支持 + - * / // % ** 与括号；函数：abs/min/max/round/sqrt/log/log2/log10/exp/sin/cos/tan/asin/acos/atan/floor/ceil；常量：pi/e/tau；指数绝对值超过 1000 报错。
    【输出结构】ok=true -> data={expression: string, result: number}；ok=false -> error.code=INVALID_INPUT（语法错/不支持的元素/NaN 或无穷）。
    【限制】不支持变量赋值、比较、字符串、列表、导入；幂等。
    【示例】{"expression": "(3 + 4) * sqrt(16)"} -> result=28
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
    "area": {"mm2": 1e-6, "cm2": 1e-4, "m2": 1.0, "km2": 1e6,
             "in2": 0.00064516, "ft2": 0.09290304, "acre": 4046.8564224,
             "ha": 10000.0},
    "volume": {"ml": 0.001, "l": 1.0, "m3": 1000.0,
               "cm3": 0.001, "tsp": 0.00492892, "tbsp": 0.0147868,
               "floz": 0.0295735, "gal": 3.785411784},
    "speed": {"mps": 1.0, "kmh": 0.277777778, "mph": 0.44704,
              "kn": 0.514444444, "fps": 0.3048},
}


def unit_convert(
    value: Annotated[float, Field(description="待换算数值")],
    from_unit: Annotated[str, Field(description="源单位（大小写不敏感）")],
    to_unit: Annotated[str, Field(description="目标单位")],
) -> ToolResult:
    """单位换算：长度/重量/存储/面积/体积/速度/温度。

    【何时使用】统一口径比较（MB vs MiB、公里 vs 英里）；换算报表单位；把外部数据对齐到内部标准。
    【何时不用】需要汇率换算本工具不支持；需要时间区间请用时间域工具。
    【输入口径】单位大小写不敏感；storage 按 1024 进制（1KB=1024B）；温度用 C/F/K（K 也接受 KELVIN）；其余单位见下方「示例」列出的可换算集合。
    【输出结构】ok=true -> data={value, from_unit, to_unit, result, category}；ok=false -> error.code ∈ {INVALID_INPUT, UNSUPPORTED}（跨类别无法换算）。
    【限制】同类别内换算；不做货币与能量换算；幂等。
    【示例】{"value": 1, "from_unit": "km", "to_unit": "mi"} -> result=0.621371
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
                upper = {k.upper(): v2 for k, v2 in table.items()}
                if fu in upper and tu in upper:
                    category = cat
                    result = v * upper[fu] / upper[tu]
                    break
            if category is None:
                return fail(ErrCode.UNSUPPORTED,
                            f"无法换算 {from_unit} → {to_unit}；单位必须在同一类别内"
                            "（length/weight/storage/area/volume/speed/temperature）")
    except (KeyError, OverflowError):
        return fail(ErrCode.INVALID_INPUT, f"无法换算 {from_unit} → {to_unit}")

    return ok({"value": v, "from_unit": from_unit, "to_unit": to_unit,
               "result": result, "category": category})


def calc_statistics(
    numbers: Annotated[list[float] | None, Field(description="数值列表；为空时改用 values 文本")] = None,
    values: Annotated[str, Field(description="空白/逗号分隔的数值文本（与 numbers 二选一）")] = "",
    percentiles: Annotated[list[int] | None, Field(description="要计算的分位数（0-100），如 [25,50,75]；默认 [50]")] = None,
) -> ToolResult:
    """计算数值列表的描述统计（均值/中位数/分位/标准差/极值）。

    【何时使用】数据分析的第一步；对比两组指标；给出汇报里的“平均/中位/波动”。
    【何时不用】需要分组汇总请用 data_table_ops(group)；需要加权平均请用 calc_weighted_average。
    【输入口径】numbers 与 values 二选一；分位数用线性插值（与 numpy 默认一致）；标准差为总体标准差（population）。
    【输出结构】ok=true -> data={count, sum, mean, median, stddev, min, max, range, percentiles: object}；ok=false -> error.code=INVALID_INPUT（空列表/非数值）。
    【限制】单变量统计；不做异常值剔除；不做加权；幂等。
    【示例】{"numbers": [1,2,3,4]} -> mean=2.5, median=2.5
    """
    nums: list[float] = []
    if numbers:
        nums = [float(n) for n in numbers]
    elif values and values.strip():
        raw = values.replace(",", " ").split()
        try:
            nums = [float(x) for x in raw]
        except ValueError:
            return fail(ErrCode.INVALID_INPUT, "values 中存在非数值项")
    if not nums:
        return fail(ErrCode.INVALID_INPUT, "numbers 或 values 必须提供非空数值")
    pcts = percentiles if percentiles else [50]
    srt = sorted(nums)
    n = len(srt)
    mean = sum(srt) / n
    if n % 2:
        median = srt[n // 2]
    else:
        median = (srt[n // 2 - 1] + srt[n // 2]) / 2
    var = sum((x - mean) ** 2 for x in srt) / n
    pct_values: dict[str, float] = {}
    for p in pcts:
        if not 0 <= p <= 100:
            return fail(ErrCode.INVALID_INPUT, f"分位数必须在 0-100 之间: {p}")
        k = (len(srt) - 1) * (p / 100)
        lo, hi = math.floor(k), math.ceil(k)
        if lo == hi:
            pct_values[f"p{p}"] = srt[int(k)]
        else:
            pct_values[f"p{p}"] = srt[lo] * (hi - k) + srt[hi] * (k - lo)
    return ok({
        "count": n,
        "sum": sum(srt),
        "mean": round(mean, 6),
        "median": round(median, 6),
        "stddev": round(math.sqrt(var), 6),
        "min": srt[0],
        "max": srt[-1],
        "range": round(srt[-1] - srt[0], 6),
        "percentiles": {k: round(v, 6) for k, v in pct_values.items()},
    })


def calc_percent_change(
    old_value: Annotated[float, Field(description="基期值")],
    new_value: Annotated[float, Field(description="对比期值")],
    direction: Annotated[Literal["increase", "decrease"], Field(description="增长还是下降：increase/decrease；默认 increase")] = "increase",
    decimals: Annotated[int, Field(ge=0, le=10, description="百分比保留小数位；默认 2")] = 2,
) -> ToolResult:
    """计算两个数值之间的绝对变化与百分比变化。

    【何时使用】同比/环比计算；目标完成率；价格调整幅度；指标异动幅度。
    【何时不用】需要多期序列统计请用 calc_statistics 或 data_table_ops(group)。
    【输入口径】百分比 = (新-旧)/旧 × 100；基期为 0 时百分比无意义（返回百分比为 null 并在 message 说明）；direction 只影响措辞字段。
    【输出结构】ok=true -> data={absolute_change, percent_change, ratio, direction, from, to}；ok=false -> error.code=INVALID_INPUT。
    【限制】只处理两个点；不做复合增长率；幂等。
    【示例】{"old_value": 100, "new_value": 120} -> percent_change=20.0
    """
    try:
        o, n = float(old_value), float(new_value)
    except (TypeError, ValueError):
        return fail(ErrCode.INVALID_INPUT, "old_value 与 new_value 必须是数值")
    absolute = n - o
    if o == 0:
        percent = None
    else:
        percent = round(absolute / abs(o) * 100, decimals)
    ratio = None if o == 0 else round(n / o, 6)
    return ok({
        "absolute_change": round(absolute, 6),
        "percent_change": percent,
        "ratio": ratio,
        "direction": direction,
        "from": o,
        "to": n,
    })


def calc_number_format(
    value: Annotated[float, Field(description="待格式化数值")],
    style: Annotated[Literal["plain", "thousands", "percent", "currency"], Field(description="格式：plain/thousands/percent/currency；默认 plain")] = "plain",
    decimals: Annotated[int, Field(ge=0, le=6, description="小数位数；默认 2")] = 2,
    currency: Annotated[str, Field(description="货币符号（style=currency 时生效）；默认 ¥")] = "¥",
    thousands_sep: Annotated[str, Field(description="千分位分隔符；默认逗号")] = ",",
) -> ToolResult:
    """按千分位/百分比/货币样式格式化数值。

    【何时使用】报表与文案里的数字呈现（金额、百分比、大数）；统一千分位与小数位。
    【何时不用】需要货币换算本工具不做；需要做统计请用 calc_statistics。
    【输入口径】percent 样式会把原值当作“已经是百分数”还是“比例”？本工具按比例处理：0.25 -> 25.00%；decimals 控制小数位。
    【输出结构】ok=true -> data={formatted: string, value: float, style: string}；ok=false -> error.code=INVALID_INPUT。
    【限制】不做四舍五入外的其它舍入策略；不处理大数缩写（万/亿）；幂等。
    【示例】{"value": 1234567.891, "style": "thousands", "decimals": 2} -> formatted="1,234,567.89"
    """
    try:
        v = float(value)
    except (TypeError, ValueError):
        return fail(ErrCode.INVALID_INPUT, "value 必须是数值")
    if style == "percent":
        text = f"{v * 100:.{decimals}f}%"
    elif style == "currency":
        text = f"{currency}{v:,.{decimals}f}"
    elif style == "thousands":
        text = f"{v:,.{decimals}f}"
    else:
        text = f"{v:.{decimals}f}"
    if thousands_sep != "," and style in {"thousands", "currency"}:
        text = text.replace(",", thousands_sep)
    return ok({"formatted": text, "value": v, "style": style})


def calc_ratio(
    numerator: Annotated[float, Field(description="分子")],
    denominator: Annotated[float, Field(description="分母")],
    as_percent: Annotated[bool, Field(description="是否返回百分比形式；默认 false")] = False,
    simplify: Annotated[bool, Field(description="是否约分为最简整数比（分子分母均为整数时有效）；默认 false")] = False,
) -> ToolResult:
    """计算两个数的比值（可约分、可转百分比）。

    【何时使用】比率指标（合格率、占比、命中/请求）；把「3:5」写成小数或百分比。
    【何时不用】需要多组占比比较请用 data_table_ops(group)。
    【输入口径】分母为 0 时返回 UNSUPPORTED（比率无定义）；simplify 仅在两数均为整数时生效（用最大公约数约分）。
    【输出结构】ok=true -> data={ratio, numerator, denominator, percent, simplified?}；ok=false -> error.code ∈ {INVALID_INPUT, UNSUPPORTED}。
    【限制】不处理负号语义；不计算置信区间；幂等。
    【示例】{"numerator": 3, "denominator": 4, "as_percent": true} -> ratio=0.75, percent=75.0
    """
    try:
        a, b = float(numerator), float(denominator)
    except (TypeError, ValueError):
        return fail(ErrCode.INVALID_INPUT, "numerator 与 denominator 必须是数值")
    if b == 0:
        return fail(ErrCode.UNSUPPORTED, "分母为 0，比率无定义")
    data = {"ratio": round(a / b, 6), "numerator": a, "denominator": b, "percent": round(a / b * 100, 4)}
    if simplify and float(a).is_integer() and float(b).is_integer():
        from math import gcd
        g = gcd(int(abs(a)), int(abs(b))) or 1
        data["simplified"] = f"{int(a) // g}:{int(b) // g}"
    return ok(data)


def calc_compound_interest(
    principal: Annotated[float, Field(description="本金")],
    rate: Annotated[float, Field(description="年化利率（小数，如 0.05 表示 5%）")],
    years: Annotated[float, Field(description="年限（可为小数）")],
    compounds_per_year: Annotated[int, Field(ge=1, le=3650, description="每年复利次数；默认 1")] = 1,
) -> ToolResult:
    """计算复利终值与利息。

    【何时使用】投资/借贷测算；估算长期复利效果；对比不同复利频率。
    【何时不用】需要逐年明细表请自行按年迭代；不含税费与通胀。
    【输入口径】公式 A = P(1 + r/n)^(n·t)；rate 为小数（0.05 = 5%）；compounds_per_year=1 为年复利。
    【输出结构】ok=true -> data={final_amount, interest, principal, rate, years, compounds_per_year}；ok=false -> error.code=INVALID_INPUT（利率过小导致非实数等）。
    【限制】不支持连续复利以外的附加费用；幂等。
    【示例】{"principal": 1000, "rate": 0.05, "years": 2} -> final_amount≈1102.5
    """
    try:
        p, r, t = float(principal), float(rate), float(years)
    except (TypeError, ValueError):
        return fail(ErrCode.INVALID_INPUT, "principal/rate/years 必须是数值")
    if r <= -1:
        return fail(ErrCode.INVALID_INPUT, "rate 必须大于 -1")
    n = compounds_per_year
    try:
        final = p * (1 + r / n) ** (n * t)
    except (OverflowError, ZeroDivisionError) as e:
        return fail(ErrCode.INVALID_INPUT, f"计算失败: {e}")
    return ok({
        "final_amount": round(final, 6),
        "interest": round(final - p, 6),
        "principal": p,
        "rate": r,
        "years": t,
        "compounds_per_year": n,
    })


def calc_weighted_average(
    values: Annotated[list[float], Field(description="数值列表")],
    weights: Annotated[list[float], Field(description="权重列表（与 values 等长）")],
) -> ToolResult:
    """计算加权平均数。

    【何时使用】综合评分（各维度按权重加权）；按曝光量加权的转化率；指数加权指标。
    【何时不用】等权平均直接用 calc_statistics；权重是概率分布时用 calc_statistics 的 mean。
    【输入口径】权重需为非负数；权重和为 0 时报错；结果保留 6 位小数。
    【输出结构】ok=true -> data={weighted_average, weight_sum, count}；ok=false -> error.code=INVALID_INPUT（长度不等/权重非法/权重和为 0）。
    【限制】权重不必归一化（内部会除以权重和）；幂等。
    【示例】{"values": [80, 90], "weights": [3, 1]} -> weighted_average=82.5
    """
    if not values or not weights:
        return fail(ErrCode.INVALID_INPUT, "values 与 weights 不能为空")
    if len(values) != len(weights):
        return fail(ErrCode.INVALID_INPUT, f"values 与 weights 长度不一致: {len(values)} vs {len(weights)}")
    if any(w < 0 for w in weights):
        return fail(ErrCode.INVALID_INPUT, "权重不能为负数")
    total_w = sum(weights)
    if total_w == 0:
        return fail(ErrCode.INVALID_INPUT, "权重之和为 0")
    wa = sum(v * w for v, w in zip(values, weights)) / total_w
    return ok({"weighted_average": round(wa, 6), "weight_sum": total_w, "count": len(values)})


def calc_gcd_lcm(
    a: Annotated[int, Field(description="整数 A")],
    b: Annotated[int, Field(description="整数 B")],
) -> ToolResult:
    """计算两个整数的最大公约数与最小公倍数。

    【何时使用】批量周期对齐（两条流水线的公共周期）；分批切分的最优块大小；数字规律题。
    【何时不用】需要实数运算请用 calc_eval。
    【输入口径】取绝对值计算（负数按正数处理）；结果为非负整数。
    【输出结构】ok=true -> data={gcd, lcm, a, b}；ok=false -> error.code=INVALID_INPUT（非整数）。
    【限制】只支持两个数（多个数请多次调用）；幂等。
    【示例】{"a": 12, "b": 18} -> gcd=6, lcm=36
    """
    try:
        x, y = int(a), int(b)
    except (TypeError, ValueError):
        return fail(ErrCode.INVALID_INPUT, "a 与 b 必须是整数")
    x, y = abs(x), abs(y)
    if x == 0 or y == 0:
        return fail(ErrCode.INVALID_INPUT, "不能为 0")
    from math import gcd
    g = gcd(x, y)
    return ok({"gcd": g, "lcm": abs(x * y) // g, "a": x, "b": y})


def calc_round_to(
    value: Annotated[float, Field(description="待取整的数值")],
    step: Annotated[float, Field(description="取整步长，如 0.5、5、100；默认 1")] = 1,
    mode: Annotated[Literal["nearest", "up", "down", "floor", "ceil"], Field(description="取整方式：nearest/up/down/floor/ceil；默认 nearest")] = "nearest",
) -> ToolResult:
    """按步长取整（四舍五入/向上/向下/取整到整数）。

    【何时使用】分桶计费与配额（按 100 取整）；把浮点结果对齐到可读刻度；统计直方图分箱。
    【何时不用】只想做普通四舍五入请用 calc_number_format 或 calc_eval(round(...))。
    【输入口径】step 必须为正数；nearest 用四舍五入（远离零方向对称）；up/down 按绝对值方向取整。
    【输出结构】ok=true -> data={result, value, step, mode}；ok=false -> error.code=INVALID_INPUT（step<=0）。
    【限制】浮点误差可能带来边界差异（如 2.5*0.1）；幂等。
    【示例】{"value": 123, "step": 50, "mode": "nearest"} -> result=100
    """
    try:
        v = float(value)
        st = float(step)
    except (TypeError, ValueError):
        return fail(ErrCode.INVALID_INPUT, "value 与 step 必须是数值")
    if st <= 0:
        return fail(ErrCode.INVALID_INPUT, "step 必须为正数")
    if mode == "nearest":
        result = math.floor(v / st + 0.5) * st
    elif mode == "up":
        result = math.ceil(v / st) * st
    elif mode == "down":
        result = math.floor(v / st) * st
    elif mode == "floor":
        result = math.floor(v)
    elif mode == "ceil":
        result = math.ceil(v)
    else:
        return fail(ErrCode.UNSUPPORTED, f"不支持的 mode: {mode}")
    return ok({"result": round(result, 10), "value": v, "step": st, "mode": mode})
