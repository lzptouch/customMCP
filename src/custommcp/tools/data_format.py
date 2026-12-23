"""数据格式域工具（P1）。本地解析、无外部副作用；输入上限防撑爆上下文。"""

from __future__ import annotations

import csv
import io
import json

import yaml

from ..errors import ErrCode, fail, ok

_MAX_INPUT_CHARS = 500_000
_MAX_ROWS = 10_000


def _check(data: str) -> dict | None:
    if not isinstance(data, str):
        return fail(ErrCode.INVALID_INPUT, "data 必须是字符串")
    if len(data) > _MAX_INPUT_CHARS:
        return fail(ErrCode.TOO_LARGE, f"输入超过 {_MAX_INPUT_CHARS} 字符上限")
    return None


def data_csv_preview(csv_text: str, max_rows: int = 20, delimiter: str = ",") -> dict:
    """探测 CSV 结构并预览：列名、行列数、类型推断、前几行样例。

    Args:
        csv_text: CSV 文本内容。
        max_rows: 预览样例行数（上限 200）。
        delimiter: 分隔符，默认逗号。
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


def data_format_convert(data: str, from_format: str = "json", to_format: str = "yaml") -> dict:
    """小数据量格式互转：json | yaml | csv（CSV 仅作为输出或首行为表头的输入）。

    Args:
        data: 源格式文本。
        from_format: json | yaml | csv。
        to_format: json | yaml | csv。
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


def markdown_table_render(rows: str, caption: str = "") -> dict:
    """把 JSON 对象列表渲染为 Markdown 表格。

    Args:
        rows: JSON 数组字符串，元素为对象。
        caption: 可选表格标题（caption 标签）。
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

    def cell(v) -> str:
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
