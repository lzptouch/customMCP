"""数据格式与结构域工具（11 个）。本地解析，无外部副作用；输入上限防撑爆上下文。"""

from __future__ import annotations
import csv
import io
import json
import re
from typing import Annotated, Any, Literal

import yaml
from pydantic import Field

from ..errors import ErrCode, fail, ok
from ..schemas import ToolResult

_MAX_INPUT_CHARS = 500_000
_MAX_ROWS = 10_000

_Format = Literal["json", "yaml", "csv"]
_TableOp = Literal["filter", "sort", "group", "dedupe"]
_ChartType = Literal["bar", "line", "area", "pie", "scatter"]


def _check(data: str) -> ToolResult | None:
    if not isinstance(data, str):
        return fail(ErrCode.INVALID_INPUT, "data 必须是字符串")
    if len(data) > _MAX_INPUT_CHARS:
        return fail(ErrCode.TOO_LARGE, f"输入超过 {_MAX_INPUT_CHARS} 字符上限")
    return None


def data_csv_preview(
    csv_text: Annotated[str, Field(description="CSV 文本内容，首行视为表头")],
    max_rows: Annotated[int, Field(ge=1, le=200, description="预览样例行数；默认 20")] = 20,
    delimiter: Annotated[str, Field(description="字段分隔符，默认逗号；TSV 可传 \"\\t\"")] = ",",
) -> ToolResult:
    """探测 CSV 结构并预览：列名、行列数、类型推断、前几行样例。

    【何时使用】拿到 CSV 先看结构再决定怎么处理；判断某列是数字还是文本；发现列数不齐的行。
    【何时不用】要真正过滤排序聚合请用 data_table_ops；要转成其他格式请用 data_format_convert。
    【输入口径】首行固定为表头；类型推断只识别 int/float/bool/str；数值列会给出 min/max。
    【输出结构】ok=true -> data={columns, column_count, row_count, ragged_rows, sample_rows}；ok=false -> error.code ∈ {INVALID_INPUT, TOO_LARGE}（行数超 10000）。
    【限制】不做编码猜测（请先确保 UTF-8）；不解析引号外的换行；幂等。
    【示例】{"csv_text": "name,age\\n张三,30\\n"} -> column_count=2, row_count=1
    """
    err = _check(csv_text)
    if err:
        return err
    max_rows = max(1, min(max_rows, 200))
    try:
        reader = csv.reader(io.StringIO(csv_text), delimiter=delimiter)
        rows = []
        for i, row in enumerate(reader):
            rows.append(row)
            if i >= _MAX_ROWS:
                return fail(ErrCode.TOO_LARGE, f"CSV 超过 {_MAX_ROWS} 行上限")
    except csv.Error as e:
        return fail(ErrCode.INVALID_INPUT, f"CSV 解析失败: {e}")

    if not rows:
        return fail(ErrCode.INVALID_INPUT, "CSV 内容为空")
    header, body = rows[0], rows[1:]
    width = len(header)
    ragged = any(len(r) != width for r in body)

    def infer(values: list[str]) -> str:
        kinds = set()
        for v in values:
            v = v.strip()
            if v == "":
                continue
            try:
                int(v)
                kinds.add("int")
                continue
            except ValueError:
                pass
            try:
                float(v)
                kinds.add("float")
                continue
            except ValueError:
                pass
            if v.lower() in {"true", "false"}:
                kinds.add("bool")
            else:
                kinds.add("str")
        if not kinds:
            return "empty"
        if kinds <= {"int"}:
            return "int"
        if kinds <= {"int", "float"}:
            return "float"
        if kinds <= {"bool"}:
            return "bool"
        return "str"

    columns = []
    for ci, name in enumerate(header):
        values = [r[ci] for r in body if ci < len(r)]
        numeric = [v for v in values if v.strip()]
        col = {"name": name, "inferred_type": infer(values), "non_empty": len(numeric)}
        if infer(values) in {"int", "float"} and numeric:
            try:
                col["min"] = min(float(v) for v in numeric)
                col["max"] = max(float(v) for v in numeric)
            except ValueError:
                pass
        columns.append(col)

    return ok({
        "columns": columns,
        "column_count": width,
        "row_count": len(body),
        "ragged_rows": ragged,
        "sample_rows": body[:max_rows],
    })


def data_format_convert(
    data: Annotated[str, Field(description="源格式文本")],
    from_format: Annotated[_Format, Field(description="源格式：json/yaml/csv；默认 json")] = "json",
    to_format: Annotated[_Format, Field(description="目标格式：json/yaml/csv；默认 yaml")] = "yaml",
) -> ToolResult:
    """小数据量格式互转：json / yaml / csv。

    【何时使用】把接口返回 JSON 转 YAML 便于阅读；CSV 转 JSON 喂给其他工具；生成配置文件片段。
    【何时不用】大文件（万行以上）请用脚本处理；需要保留注释/锚点请手工处理。
    【输入口径】csv 输入用首行作表头；yaml 使用 safe_load（不支持自定义 tag 与锚点展开）；json 输出带 2 空格缩进且保留中文。
    【输出结构】ok=true -> data={result: string, from, to}；ok=false -> error.code ∈ {INVALID_INPUT, UNSUPPORTED, TOO_LARGE}。
    【限制】CSV 输出要求元素为对象列表；不做类型推断转换；幂等。
    【示例】{"data": "{\"a\": 1}", "from_format": "json", "to_format": "yaml"} -> result="a: 1"
    """
    err = _check(data)
    if err:
        return err
    try:
        if from_format == "json":
            obj = json.loads(data)
        elif from_format == "yaml":
            obj = yaml.safe_load(data)
        elif from_format == "csv":
            reader = csv.DictReader(io.StringIO(data))
            obj = list(reader)
        else:
            return fail(ErrCode.UNSUPPORTED, f"不支持的源格式: {from_format}")

        if to_format == "json":
            out = json.dumps(obj, ensure_ascii=False, indent=2)
        elif to_format == "yaml":
            out = yaml.safe_dump(obj, allow_unicode=True, sort_keys=False)
        elif to_format == "csv":
            if isinstance(obj, dict):
                obj = [obj]
            if not isinstance(obj, list) or not obj:
                return fail(ErrCode.INVALID_INPUT, "CSV 输出需要对象列表")
            if not all(isinstance(r, dict) for r in obj):
                return fail(ErrCode.INVALID_INPUT, "CSV 输出需要对象列表（元素必须是对象）")
            keys = list(dict.fromkeys(k for r in obj for k in r))
            buf = io.StringIO()
            writer = csv.DictWriter(buf, fieldnames=keys)
            writer.writeheader()
            writer.writerows(obj)
            out = buf.getvalue()
        else:
            return fail(ErrCode.UNSUPPORTED, f"不支持的目标格式: {to_format}")
    except (json.JSONDecodeError, yaml.YAMLError, csv.Error, ValueError) as e:
        return fail(ErrCode.INVALID_INPUT, f"转换失败: {e}", retryable=False)
    return ok({"result": out[:_MAX_INPUT_CHARS], "from": from_format, "to": to_format})


def markdown_table_render(
    rows: Annotated[str, Field(description="JSON 数组字符串，元素为对象")],
    caption: Annotated[str, Field(description="可选表格标题（caption 标签）；默认空")] = "",
) -> ToolResult:
    """把 JSON 对象列表渲染为 Markdown 表格。

    【何时使用】把结构化结果贴进报告/Issue/评论；生成可读表格而不是裸 JSON。
    【何时不用】列数很多（>50）或行数很多（>500）请改用其他形式；需要排序过滤请先用 data_table_ops。
    【输入口径】rows 为 JSON 数组（对象会自动包成单元素数组）；列取所有键的并集（按出现顺序）。
    【输出结构】ok=true -> data={markdown: string, rows: int, columns: int}；ok=false -> error.code ∈ {INVALID_INPUT, TOO_LARGE}。
    【限制】单元格中的 | 转义为 \\vert、换行转 <br>；上限 50 列 × 500 行；幂等。
    【示例】{"rows": "[{\"a\": 1}]"} -> markdown 含 "| a |"
    """
    err = _check(rows)
    if err:
        return err
    try:
        obj = json.loads(rows)
    except json.JSONDecodeError as e:
        return fail(ErrCode.INVALID_INPUT, f"rows 不是合法 JSON: {e}")
    if isinstance(obj, dict):
        obj = [obj]
    if not isinstance(obj, list) or not obj or not all(isinstance(r, dict) for r in obj):
        return fail(ErrCode.INVALID_INPUT, "rows 必须是非空 JSON 对象数组")

    headers = list(dict.fromkeys(k for r in obj for k in r))
    if len(headers) > 50 or len(obj) > 500:
        return fail(ErrCode.TOO_LARGE, "表格上限 50 列 × 500 行")

    def cell(v: Any) -> str:
        s = "" if v is None else str(v)
        return s.replace("|", "\\vert").replace("\n", "<br>")

    lines = []
    if caption:
        lines.append(f"<caption>{caption}</caption>")
    lines.append("| " + " | ".join(headers) + " |")
    lines.append("|" + "---|" * len(headers))
    for r in obj:
        lines.append("| " + " | ".join(cell(r.get(h)) for h in headers) + " |")
    return ok({"markdown": "\n".join(lines), "rows": len(obj), "columns": len(headers)})


def _jsonpath_tokens(path: str) -> list[str] | None:
    """解析 JSONPath-lite：$.a.b[0].c、$.items[*].name、$..x 不支持。"""
    if not isinstance(path, str) or not path.startswith("$"):
        return None
    tokens: list[str] = []
    for part in re.findall(r"\.([A-Za-z_][A-Za-z0-9_]*)|\[(\d+|\*)\]", path):
        tokens.append(part[0] or part[1])
    return tokens


def _apply_tokens(obj: Any, tokens: list[str]) -> list[Any]:
    current = [obj]
    for tok in tokens:
        nxt: list[Any] = []
        for cur in current:
            if tok == "*":
                if isinstance(cur, list):
                    nxt.extend(cur)
                elif isinstance(cur, dict):
                    nxt.extend(cur.values())
            elif tok.isdigit():
                if isinstance(cur, list):
                    idx = int(tok)
                    if idx < len(cur):
                        nxt.append(cur[idx])
            else:
                if isinstance(cur, dict) and tok in cur:
                    nxt.append(cur[tok])
        current = nxt
    return current


def data_json_query(
    data: Annotated[str, Field(description="JSON 文本（对象或数组）")],
    path: Annotated[str, Field(description="JSONPath-lite 路径，如 $.data.items[0].name 或 $.items[*].id；必须以 $ 开头")],
    multiple: Annotated[bool, Field(description="是否返回全部匹配（遇到 [*] 时为 true）；默认 true")] = True,
) -> ToolResult:
    """按路径从 JSON 中取值（JSONPath-lite 子集）。

    【何时使用】从接口返回里挖某个字段；批量抽取数组里的字段；做数据结构探查。
    【何时不用】需要过滤/聚合请用 data_table_ops；需要比较两棵树请用 data_json_diff。
    【输入口径】支持 $.key、$.a.b、$[0]、$.items[*]；不支持递归下降（..）、过滤表达式（[?()]）与脚本表达式。
    【输出结构】ok=true -> data={matches: array, count: int, value: any|null}；ok=false -> error.code=INVALID_INPUT（路径非法/JSON 非法）。
    【限制】路径不存在时返回空匹配（count=0）而非报错；幂等。
    【示例】{"data": "{\"a\":{\"b\":[1,2]}}", "path": "$.a.b[*]"} -> matches=[1,2]
    """
    err = _check(data)
    if err:
        return err
    tokens = _jsonpath_tokens(path)
    if tokens is None:
        return fail(ErrCode.INVALID_INPUT, f"路径非法（需以 $ 开头）: {path!r}")
    try:
        obj = json.loads(data)
    except json.JSONDecodeError as e:
        return fail(ErrCode.INVALID_INPUT, f"data 不是合法 JSON: {e}")
    matches = _apply_tokens(obj, tokens)
    if not multiple and len(matches) > 1:
        matches = matches[:1]
    return ok({"matches": matches, "count": len(matches), "value": matches[0] if matches else None})


def _diff(a: Any, b: Any, path: str, out: dict, ignore_order: bool) -> None:
    if isinstance(a, dict) and isinstance(b, dict):
        for k in a.keys() - b.keys():
            out["removed"].append(f"{path}.{k}")
        for k in b.keys() - a.keys():
            out["added"].append(f"{path}.{k}")
        for k in a.keys() & b.keys():
            _diff(a[k], b[k], f"{path}.{k}", out, ignore_order)
    elif isinstance(a, list) and isinstance(b, list):
        if ignore_order:
            sa, sb = sorted(map(lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False), a)), \
                sorted(map(lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False), b))
            if sa != sb:
                out["changed"].append(path)
            return
        if len(a) != len(b):
            out["changed"].append(f"{path} (长度 {len(a)} -> {len(b)})")
        for i, (x, y) in enumerate(zip(a, b)):
            _diff(x, y, f"{path}[{i}]", out, ignore_order)
    elif a != b:
        out["changed"].append(f"{path}: {a!r} -> {b!r}")


def data_json_diff(
    data_a: Annotated[str, Field(description="基准 JSON 文本")],
    data_b: Annotated[str, Field(description="对比 JSON 文本")],
    ignore_order: Annotated[bool, Field(description="数组比较时是否忽略顺序；默认 false")] = False,
) -> ToolResult:
    """比较两个 JSON 的结构化差异（键增删、值变化、数组长度）。

    【何时使用】校验接口返回是否变化；对比两份配置；确认一次改动影响了哪些字段。
    【何时不用】要看逐行文本差异请用 text_diff；只查某个值请用 data_json_query。
    【输入口径】path 用点号与下标表示；对象按键集合比较，数组默认按位置比较（ignore_order=true 时按内容多重集合比较）。
    【输出结构】ok=true -> data={added: string[], removed: string[], changed: string[], equal: bool}；ok=false -> error.code=INVALID_INPUT（JSON 非法）。
    【限制】不比较数值 1 与 1.0 的差异（JSON 等值比较）；不给出语义解释；幂等。
    【示例】{"data_a": "{\"a\":1}", "data_b": "{\"a\":2}"} -> changed 含 ".a: 1 -> 2"
    """
    for d in (data_a, data_b):
        err = _check(d)
        if err:
            return err
    try:
        a = json.loads(data_a)
        b = json.loads(data_b)
    except json.JSONDecodeError as e:
        return fail(ErrCode.INVALID_INPUT, f"JSON 解析失败: {e}")
    out = {"added": [], "removed": [], "changed": []}
    _diff(a, b, "$", out, ignore_order)
    return ok({**out, "equal": not (out["added"] or out["removed"] or out["changed"])})


def data_table_ops(
    csv_text: Annotated[str, Field(description="CSV 文本，首行表头")],
    op: Annotated[_TableOp, Field(description="操作：filter/sort/group/dedupe；默认 filter")] = "filter",
    column: Annotated[str, Field(description="操作涉及的列名；sort/group 必填")] = "",
    where: Annotated[str, Field(description="过滤条件，形如 age>30 且 city=北京（支持 > >= < <= != = 与 and/or）；仅 filter 使用")] = "",
    order: Annotated[Literal["asc", "desc"], Field(description="排序方向；默认 asc")] = "asc",
    agg: Annotated[Literal["count", "sum", "avg", "min", "max"], Field(description="分组聚合方式：count/sum/avg/min/max；仅 group 使用")] = "count",
    value_col: Annotated[str, Field(description="被聚合的数值列名；仅 group 使用，缺省用 column 自身")] = "",
) -> ToolResult:
    """对 CSV 做过滤、排序、分组聚合或去重。

    【何时使用】取满足条件的行；按列排序出榜单；按维度汇总数量或求和；找重复记录。
    【何时不用】需要写回文件请用 file_write；复杂 SQL 请交给数据库。
    【输入口径】where 支持 `列 op 值`（op 为 > >= < <= != =），值可带引号，多个条件用 and/or 连接；group 按 column 分组、对 value_col（缺省为 column 自身）做 agg；sort 按 column 排序（数值列按数值排序）。
    【输出结构】ok=true -> data={rows: object[], row_count: int, summary: object}；ok=false -> error.code ∈ {INVALID_INPUT（列不存在/条件非法）, TOO_LARGE, UNSUPPORTED}。
    【限制】单表、内存处理；CSV 上限 10000 行；条件求值为简单字面量比较；幂等。
    【示例】{"csv_text": "a,b\\n1,x\\n2,y", "op": "filter", "where": "a>1"} -> row_count=1
    """
    err = _check(csv_text)
    if err:
        return err
    try:
        reader = csv.DictReader(io.StringIO(csv_text))
        fieldnames = reader.fieldnames or []
        rows = list(reader)
    except csv.Error as e:
        return fail(ErrCode.INVALID_INPUT, f"CSV 解析失败: {e}")
    if len(rows) > _MAX_ROWS:
        return fail(ErrCode.TOO_LARGE, f"CSV 超过 {_MAX_ROWS} 行上限")
    if not fieldnames:
        return fail(ErrCode.INVALID_INPUT, "CSV 内容为空或缺少表头")

    def num(v: Any) -> float | None:
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    if op == "filter":
        if not where:
            return fail(ErrCode.INVALID_INPUT, "filter 需要 where 条件")
        expr = where.replace(" AND ", " and ").replace(" OR ", " or ").replace("且", " and ").replace("或", " or ")
        parts = re.split(r"\s+and\s+|\s+or\s+", expr, flags=re.IGNORECASE)
        clauses = []
        for part in parts:
            m = re.match(r"^\s*([^<>=!]+?)\s*(>=|<=|!=|>|<|=)\s*(.+?)\s*$", part)
            if not m:
                return fail(ErrCode.INVALID_INPUT, f"条件无法解析: {part!r}（示例：age>30）")
            col, op_str, val = m.group(1).strip(), m.group(2), m.group(3).strip().strip("'\"")
            if col not in fieldnames:
                return fail(ErrCode.NOT_FOUND, f"列不存在: {col}（可用列: {', '.join(fieldnames)}）")
            clauses.append((col, op_str, val))

        def eval_row(row: dict) -> bool:
            results = []
            for col, op_str, val in clauses:
                cell = row.get(col, "")
                lv, rv = num(cell), num(val)
                if lv is not None and rv is not None:
                    a, b = lv, rv
                else:
                    a, b = str(cell), str(val)
                if op_str == ">":
                    results.append(a > b)
                elif op_str == ">=":
                    results.append(a >= b)
                elif op_str == "<":
                    results.append(a < b)
                elif op_str == "<=":
                    results.append(a <= b)
                elif op_str == "!=":
                    results.append(a != b)
                else:
                    results.append(a == b)
            out = results[0]
            for r in results[1:]:
                out = out or r
            return out

        filtered = [r for r in rows if eval_row(r)]
        return ok({"rows": filtered, "row_count": len(filtered), "summary": {}})

    if op == "sort":
        if not column:
            return fail(ErrCode.INVALID_INPUT, "sort 需要 column")
        if column not in fieldnames:
            return fail(ErrCode.NOT_FOUND, f"列不存在: {column}（可用列: {', '.join(fieldnames)}）")
        keyed = sorted(rows, key=lambda r: (num(r.get(column)) is None, num(r.get(column)) if num(r.get(column)) is not None else 0,
                                             str(r.get(column))), reverse=(order == "desc"))
        return ok({"rows": keyed, "row_count": len(keyed), "summary": {}})

    if op == "dedupe":
        seen: set[tuple] = set()
        kept = []
        removed = 0
        for r in rows:
            key = tuple(r.get(f, "") for f in fieldnames)
            if key in seen:
                removed += 1
                continue
            seen.add(key)
            kept.append(r)
        return ok({"rows": kept, "row_count": len(kept), "summary": {"removed": removed}})

    if op == "group":
        if not column:
            return fail(ErrCode.INVALID_INPUT, "group 需要 column")
        if column not in fieldnames:
            return fail(ErrCode.NOT_FOUND, f"列不存在: {column}（可用列: {', '.join(fieldnames)}）")
        groups: dict[str, list[dict]] = {}
        for r in rows:
            groups.setdefault(str(r.get(column, "")), []).append(r)
        summary: dict[str, Any] = {}
        for key, items in groups.items():
            if agg == "count":
                summary[key] = len(items)
            else:
                target = value_col or column
                if target not in fieldnames:
                    return fail(ErrCode.NOT_FOUND, f"数值列不存在: {target}")
                vals = [num(r.get(target)) for r in items if num(r.get(target)) is not None]
                if not vals:
                    summary[key] = None
                elif agg == "sum":
                    summary[key] = sum(vals)
                elif agg == "avg":
                    summary[key] = round(sum(vals) / len(vals), 4)
                elif agg == "min":
                    summary[key] = min(vals)
                else:
                    summary[key] = max(vals)
        return ok({"rows": [{"key": k, "value": v} for k, v in summary.items()], "row_count": len(summary), "summary": summary})

    return fail(ErrCode.UNSUPPORTED, f"不支持的 op: {op}")


def data_xml_parse(
    xml_text: Annotated[str, Field(description="XML 文本")],
    strip_namespaces: Annotated[bool, Field(description="是否去掉命名空间前缀（ns:tag -> tag）；默认 true")] = True,
) -> ToolResult:
    """把 XML 解析成 JSON 结构（元素->字典，重复元素->数组）。

    【何时使用】解析第三方 XML 接口（SAML/RSS/SOAP）；把 XML 配置转 JSON 后再做处理。
    【何时不用】HTML 解析请用 fetch_url；复杂 XML（混合内容/命名空间实体）本工具只做简化处理。
    【输入口径】重复子元素聚合为数组；属性以 @前缀 作为键；文本内容放在 #text 键；strip_namespaces=true 时去掉前缀。
    【输出结构】ok=true -> data={root: string, data: object}；ok=false -> error.code=INVALID_INPUT（XML 非法）。
    【限制】不解析外部实体（防 XXE）；不保留元素顺序以外的信息；幂等。
    【示例】{"xml_text": "<r><a>1</a></r>"} -> data={"a": "1"}
    """
    err = _check(xml_text)
    if err:
        return err
    import xml.etree.ElementTree as ET

    def node_to_obj(el: Any) -> Any:
        children = list(el)
        if not children and not el.attrib:
            return el.text or ""
        obj: dict[str, Any] = {}
        for k, v in el.attrib.items():
            obj["@" + _tag(k, strip_namespaces)] = v
        groups: dict[str, list[Any]] = {}
        for child in children:
            groups.setdefault(_tag(child.tag, strip_namespaces), []).append(node_to_obj(child))
        for k, vals in groups.items():
            obj[k] = vals[0] if len(vals) == 1 else vals
        if el.text and el.text.strip():
            obj["#text"] = el.text.strip()
        return obj

    def _tag(tag: str, strip: bool) -> str:
        return tag.split("}", 1)[-1] if strip and "}" in tag else (tag.split(":", 1)[-1] if strip and ":" in tag else tag)

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        return fail(ErrCode.INVALID_INPUT, f"XML 解析失败: {e}")
    return ok({"root": _tag(root.tag, strip_namespaces), "data": node_to_obj(root)})


def data_toml_parse(
    toml_text: Annotated[str, Field(description="TOML 文本")],
) -> ToolResult:
    """解析 TOML 为 JSON 对象。

    【何时使用】读取 pyproject/Cargo 等配置文件；校验 TOML 语法；把配置转成 JSON 给其他工具。
    【何时不用】YAML 请用 data_format_convert；不支持写回 TOML。
    【输入口径】使用 Python 标准库 tomllib；仅支持 TOML 1.0；日期时间会转成 ISO 字符串。
    【输出结构】ok=true -> data={result: object}；ok=false -> error.code=INVALID_INPUT（TOML 非法）。
    【限制】只读不写；不支持 TOML 1.1 特性；幂等。
    【示例】{"toml_text": "[a]\\nb = 1"} -> result={"a": {"b": 1}}
    """
    err = _check(toml_text)
    if err:
        return err
    import tomllib
    try:
        obj = tomllib.loads(toml_text)
    except tomllib.TOMLDecodeError as e:
        return fail(ErrCode.INVALID_INPUT, f"TOML 解析失败: {e}")
    return ok({"result": obj})


def data_ini_parse(
    ini_text: Annotated[str, Field(description="INI 文本（configparser 语法，支持分节与 key=value）")],
) -> ToolResult:
    """解析 INI 配置为 JSON 对象。

    【何时使用】读取 .ini/.cfg 风格配置；把配置转 JSON 后做校验或合并。
    【何时不用】YAML/TOML 请用对应工具；不支持写回。
    【输入口径】分节名为顶层键，无分节时归入 DEFAULT 键；key=value 或 key: value 均可；支持 # 与 ; 注释。
    【输出结构】ok=true -> data={result: object}；ok=false -> error.code=INVALID_INPUT（INI 非法）。
    【限制】只读不写；不做变量插值；幂等。
    【示例】{"ini_text": "[s]\\na=1"} -> result={"s": {"a": "1"}}
    """
    err = _check(ini_text)
    if err:
        return err
    import configparser
    cp = configparser.ConfigParser()
    try:
        cp.read_string(ini_text)
    except configparser.Error as e:
        return fail(ErrCode.INVALID_INPUT, f"INI 解析失败: {e}")
    result = {section: dict(cp[section]) for section in cp.sections()}
    defaults = dict(cp.defaults())
    if defaults:
        result["DEFAULT"] = defaults
    return ok({"result": result})


def data_chart_spec(
    rows: Annotated[str, Field(description="JSON 数组字符串，元素为对象")],
    chart_type: Annotated[_ChartType, Field(description="图表类型：bar/line/area/pie/scatter；默认 bar")] = "bar",
    label_col: Annotated[str, Field(description="标签列名（x 轴 / 扇区名）；必填")] = "",
    value_cols: Annotated[list[str] | None, Field(description="数值列名列表；默认取第一个数值列")] = None,
    title: Annotated[str, Field(description="图表标题；默认空")] = "",
) -> ToolResult:
    """把表格数据转换成图表规格（labels + series），便于前端/Inline UI 直接渲染。

    【何时使用】需要把统计结果可视化；给报告自动配图；把 CSV 结果转成图表描述。
    【何时不用】需要像素级样式控制请自行渲染；数据还不可视化时先做统计。
    【输入口径】rows 为 JSON 对象数组；label_col 指定分类列；value_cols 指定数值列（缺省取第一个可转数字的列）；数值非数字视为 0。
    【输出结构】ok=true -> data={chart_type, labels: string[], series: object[], title, unit?}；ok=false -> error.code=INVALID_INPUT（数据非法/列不存在）。
    【限制】不做聚合与排序（请先用 data_table_ops）；上限 500 行；幂等。
    【示例】{"rows": "[{\"n\":\"a\",\"v\":3}]", "label_col": "n", "value_cols": ["v"]} -> labels=["a"]
    """
    err = _check(rows)
    if err:
        return err
    try:
        obj = json.loads(rows)
    except json.JSONDecodeError as e:
        return fail(ErrCode.INVALID_INPUT, f"rows 不是合法 JSON: {e}")
    if isinstance(obj, dict):
        obj = [obj]
    if not isinstance(obj, list) or not obj or not all(isinstance(r, dict) for r in obj):
        return fail(ErrCode.INVALID_INPUT, "rows 必须是非空 JSON 对象数组")
    if len(obj) > 500:
        return fail(ErrCode.TOO_LARGE, "图表数据上限 500 行")
    if label_col not in obj[0]:
        return fail(ErrCode.NOT_FOUND, f"标签列不存在: {label_col}")
    cols = value_cols or []
    if not cols:
        for key in obj[0]:
            if key == label_col:
                continue
            try:
                float(obj[0][key])
                cols = [key]
                break
            except (TypeError, ValueError):
                continue
    if not cols:
        return fail(ErrCode.INVALID_INPUT, "未找到数值列，请显式指定 value_cols")
    for c in cols:
        if c not in obj[0]:
            return fail(ErrCode.NOT_FOUND, f"数值列不存在: {c}")
    labels = [str(r.get(label_col, "")) for r in obj]
    series = []
    for c in cols:
        vals = []
        for r in obj:
            try:
                vals.append(float(r.get(c)))
            except (TypeError, ValueError):
                vals.append(0.0)
        series.append({"name": c, "values": vals})
    data: dict[str, Any] = {"chart_type": chart_type, "labels": labels, "series": series}
    if title:
        data["title"] = title
    return ok(data)


def data_flatten(
    data: Annotated[str, Field(description="JSON 文本（对象或数组）")],
    prefix: Annotated[str, Field(description="键前缀；默认空")] = "",
    separator: Annotated[str, Field(description="层级分隔符；默认 \".\"")] = ".",
) -> ToolResult:
    """把嵌套 JSON 拍平成点号键的扁平字典。

    【何时使用】把层级数据变成可读表格；导出扁平 KV 供检索；对比两层结构的差异。
    【何时不用】需要保留层级请用 data_json_query；需要转 CSV 请用 data_format_convert。
    【输入口径】字典递归展开为 `a.b.c`；数组按 `[i]` 展开（元素为对象时）；标量原样保留。
    【输出结构】ok=true -> data={flat: object, count: int}；ok=false -> error.code=INVALID_INPUT（JSON 非法）。
    【限制】键中的点号会被视为层级（不转义）；上限 500000 字符输入；幂等。
    【示例】{"data": "{\"a\":{\"b\":1}}"} -> flat={"a.b": 1}
    """
    err = _check(data)
    if err:
        return err
    try:
        obj = json.loads(data)
    except json.JSONDecodeError as e:
        return fail(ErrCode.INVALID_INPUT, f"data 不是合法 JSON: {e}")

    flat: dict[str, Any] = {}

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}{separator}{k}" if path else str(k))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")
        else:
            flat[path] = node

    walk(obj, prefix)
    return ok({"flat": flat, "count": len(flat)})
