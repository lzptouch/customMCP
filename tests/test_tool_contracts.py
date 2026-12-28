"""工具契约门禁：描述完整性、参数 schema、输出契约、命名规范。

这些用例是「提示词工程」的自动化护栏：任何新增工具若不满足契约规范，CI 直接失败。
"""

from __future__ import annotations

import re

import pytest

from custommcp.server import TOOLS, build_server

REQUIRED_MARKERS = ["【何时使用】", "【何时不用】", "【输入口径】", "【输出结构】", "【限制】", "【示例】"]
ENUM_PARAMS = {
    "text_split.mode", "codec_convert.codec", "codec_convert.direction",
    "hash_compute.algorithm", "data_format_convert.from_format", "data_format_convert.to_format",
    "uuid_generate.version", "text_case_convert.target", "text_unique_sort.mode",
    "data_table_ops.op", "data_chart_spec.chart_type", "http_request.method",
    "dns_lookup.family", "calc_number_format.style", "calc_round_to.mode",
}


@pytest.fixture(scope="module")
def tools():
    import asyncio

    server = build_server()
    return asyncio.run(server.list_tools())


def test_tool_count_is_at_least_60(tools):
    assert len(tools) >= 60, f"工具数不足 60：当前 {len(tools)}"


def test_tool_names_are_snake_case(tools):
    for t in tools:
        assert re.fullmatch(r"^[a-z][a-z0-9_]{2,31}$", t.name), t.name


def test_tool_names_unique(tools):
    names = [t.name for t in tools]
    assert len(names) == len(set(names))


def test_descriptions_have_all_sections(tools):
    for t in tools:
        desc = t.description or ""
        for marker in REQUIRED_MARKERS:
            assert marker in desc, f"{t.name} 描述缺少 {marker}"


def test_descriptions_have_no_google_style_args_block(tools):
    for t in tools:
        desc = t.description or ""
        assert "Args:" not in desc, f"{t.name} 描述仍含 Args: 块"
        assert "Returns:" not in desc, f"{t.name} 描述仍含 Returns: 块"


def test_descriptions_length_in_range(tools):
    for t in tools:
        desc = t.description or ""
        assert 250 <= len(desc) <= 1600, f"{t.name} 描述长度 {len(desc)} 超出 [250,1600]"


def test_every_parameter_has_description(tools):
    for t in tools:
        props = t.input_schema.get("properties", {})
        for name, spec in props.items():
            assert spec.get("description"), f"{t.name}.{name} 缺少参数描述"


def test_enum_params_are_enumerated_in_schema(tools):
    for t in tools:
        for name, spec in t.input_schema.get("properties", {}).items():
            if f"{t.name}.{name}" in ENUM_PARAMS:
                assert "enum" in spec, f"{t.name}.{name} 应在 schema 中给出 enum"


def test_numeric_params_have_bounds(tools):
    for t in tools:
        for name, spec in t.input_schema.get("properties", {}).items():
            if spec.get("type") == "integer" and name in {"max_chars", "size", "count", "words", "max_rows", "limit"}:
                assert "maximum" in spec or "maximum" in str(spec.get("anyOf", "")), f"{t.name}.{name} 缺少上界"


def test_every_tool_publishes_output_schema(tools):
    for t in tools:
        assert t.output_schema, f"{t.name} 未发布 outputSchema"
        assert t.output_schema.get("type") == "object"


def test_output_schema_has_ok_and_error(tools):
    for t in tools:
        props = t.output_schema.get("properties", {})
        assert "ok" in props, f"{t.name} outputSchema 缺少 ok"
        assert "data" in props, f"{t.name} outputSchema 缺少 data"
        assert "error" in props, f"{t.name} outputSchema 缺少 error"


def test_annotations_are_consistent(tools):
    by_name = {t.name: t for t in tools}
    for fn, permission, title in TOOLS:
        t = by_name[fn.__name__]
        ann = t.annotations
        assert ann is not None
        assert ann.title == title
        assert ann.read_only_hint == (permission == "read")
        assert ann.destructive_hint == (permission == "write")
        assert ann.open_world_hint == (permission == "external")


def test_no_destructive_tool_outside_file_domain(tools):
    for t in tools:
        if t.annotations and t.annotations.destructive_hint:
            assert t.name.startswith("file_"), f"{t.name} 被标记为破坏性但不属于文件域"


def test_instructions_cover_domains_and_error_semantics():
    from custommcp.server import _INSTRUCTIONS
    for token in ["【域索引】", "【三条常用链路】", "【硬约束】", "INVALID_INPUT", "TOO_LARGE", "CUSTOMMCP_FS_ROOT"]:
        assert token in _INSTRUCTIONS, f"instructions 缺少 {token}"
    assert len(_INSTRUCTIONS) <= 2000, "instructions 过长"
