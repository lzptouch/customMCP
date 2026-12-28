"""新增工具（第二批）单元测试：文本增强、时间增强、编码增强、数据结构、计算、网络、文件、代码。"""

from __future__ import annotations

import os

import pytest

from custommcp.tools import calc, code_assist, codec, data_format, fileio, network, text, time_utils


class TestTextEnhancements:
    def test_regex_replace(self):
        r = text.text_regex_replace("a1b2", r"(\d)", r"<\1>")
        assert r["ok"] and r["data"]["result"] == "a<1>b<2>"
        assert r["data"]["replacements"] == 2

    def test_regex_replace_bad_pattern(self):
        r = text.text_regex_replace("x", "(", "y")
        assert not r["ok"] and r["error"]["code"] == "INVALID_INPUT"

    def test_unique_sort(self):
        r = text.text_unique_sort("b\na\nb", mode="unique")
        assert r["ok"] and r["data"]["items"] == ["b", "a"]
        assert r["data"]["removed"] == 1

    def test_unique_sort_numeric(self):
        r = text.text_unique_sort("10\n2\n10", mode="sort", numeric=True)
        assert r["data"]["items"] == ["2", "10"]

    def test_case_convert(self):
        assert text.text_case_convert("userProfileName", target="snake")["data"]["result"] == "user_profile_name"
        assert text.text_case_convert("user_profile_name", target="camel")["data"]["result"] == "userProfileName"
        assert text.text_case_convert("userProfileName", target="kebab")["data"]["result"] == "user-profile-name"

    def test_wrap(self):
        r = text.text_wrap("hello world", width=5)
        assert r["ok"] and r["data"]["lines"] == ["hello", "world"]

    def test_redact_phone_and_email(self):
        r = text.text_redact("联系 13800138000 或 a@b.com", types="all")
        assert r["ok"]
        assert "13800138000" not in r["data"]["redacted"]
        assert "a@b.com" not in r["data"]["redacted"]
        assert r["data"]["counts"]["phone"] == 1

    def test_similarity(self):
        r = text.text_similarity("hello", "hallo")
        assert r["ok"] and 0.7 < r["data"]["similarity"] < 0.9

    def test_markdown_lint(self):
        r = text.text_markdown_lint("## A\n### B\n")
        assert r["ok"] and r["data"]["issue_count"] >= 1

    def test_markdown_lint_ok(self):
        r = text.text_markdown_lint("# A\n## B\n")
        assert r["data"]["issue_count"] == 0


class TestTimeEnhancements:
    def test_parse_iso(self):
        r = time_utils.time_parse("2024-03-05T08:00:00Z")
        assert r["ok"] and r["data"]["iso"].startswith("2024-03-05T08:00:00")

    def test_parse_chinese(self):
        r = time_utils.time_parse("2024年3月5日")
        assert r["ok"] and r["data"]["components"]["month"] == 3

    def test_parse_bad(self):
        r = time_utils.time_parse("下周三")
        assert not r["ok"] and r["error"]["code"] == "INVALID_INPUT"

    def test_business_days_skips_weekend(self):
        # UTC 1700000000 = 2023-11-14（周二），加 1 个工作日 -> 2023-11-15（周三），无需跳周末
        r = time_utils.time_business_days(1700000000, 1, tz="UTC")
        assert r["ok"] and r["data"]["unix_ts"] == 1700086400

    def test_duration_human(self):
        r = time_utils.time_duration(93784)
        assert r["ok"] and r["data"]["human"] == "1天2小时3分4秒"

    def test_duration_iso(self):
        r = time_utils.time_duration(3600, fmt="iso8601")
        assert r["data"]["iso8601"] == "PT1H"

    def test_date_info(self):
        r = time_utils.time_date_info(1700000000, tz="UTC")
        d = r["data"]
        assert d["weekday_name"] == "周二" and d["quarter"] == 4 and d["is_leap_year"] is False

    def test_diff(self):
        r = time_utils.time_diff(0, 3600)
        assert r["ok"] and r["data"]["seconds"] == 3600


class TestCodecEnhancements:
    def test_base32(self):
        enc = codec.codec_base32("hello")["data"]["result"]
        assert enc == "NBSWY3DP"
        assert codec.codec_base32(enc, direction="decode")["data"]["result"] == "hello"

    def test_base64url(self):
        enc = codec.codec_convert("??>>", codec="base64url")["data"]["result"]
        assert "+" not in enc and "/" not in enc

    def test_jwt_decode(self):
        token = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.sig"
        r = codec.codec_jwt_decode(token)
        assert r["ok"] and r["data"]["payload"]["sub"] == "1"

    def test_jwt_bad_shape(self):
        r = codec.codec_jwt_decode("abc")
        assert not r["ok"] and r["error"]["code"] == "INVALID_INPUT"

    def test_url_build_and_parse(self):
        built = codec.codec_url_build("https://x.dev/s", {"a": "1", "b": "中"})["data"]["url"]
        assert built.startswith("https://x.dev/s?")
        parsed = codec.codec_url_parse(built)["data"]
        assert parsed["host"] == "x.dev" and parsed["params"]["b"] == "中"

    def test_unicode_escape_roundtrip(self):
        esc = codec.codec_unicode_escape("中")["data"]["result"]
        assert esc == "\\u4e2d"
        assert codec.codec_unicode_escape(esc, direction="unescape")["data"]["result"] == "中"


class TestDataEnhancements:
    def test_json_query(self):
        r = data_format.data_json_query('{"a":{"b":[1,2]}}', "$.a.b[*]")
        assert r["ok"] and r["data"]["matches"] == [1, 2]

    def test_json_query_bad_path(self):
        r = data_format.data_json_query("{}", "a.b")
        assert not r["ok"] and r["error"]["code"] == "INVALID_INPUT"

    def test_json_diff(self):
        r = data_format.data_json_diff('{"a":1}', '{"a":2}')
        assert r["ok"] and r["data"]["equal"] is False and r["data"]["changed"]

    def test_table_ops_filter(self):
        r = data_format.data_table_ops("a,b\n1,x\n2,y", "filter", where="a>1")
        assert r["ok"] and r["data"]["row_count"] == 1

    def test_table_ops_filter_bad_column(self):
        r = data_format.data_table_ops("a,b\n1,x", "filter", where="zz>1")
        assert not r["ok"] and r["error"]["code"] == "NOT_FOUND"

    def test_table_ops_group_sum(self):
        r = data_format.data_table_ops("k,v\nx,1\nx,3", "group", column="k", agg="sum", value_col="v")
        assert r["data"]["summary"] == {"x": 4.0}

    def test_table_ops_sort_desc(self):
        r = data_format.data_table_ops("k,v\nx,1\ny,2", "sort", column="v", order="desc")
        assert r["data"]["rows"][0]["k"] == "y"

    def test_xml_parse(self):
        r = data_format.data_xml_parse("<r><a>1</a><a>2</a></r>")
        assert r["ok"] and r["data"]["data"]["a"] == ["1", "2"]

    def test_toml_parse(self):
        r = data_format.data_toml_parse("[a]\nb = 1")
        assert r["ok"] and r["data"]["result"] == {"a": {"b": 1}}

    def test_ini_parse(self):
        r = data_format.data_ini_parse("[s]\na=1")
        assert r["ok"] and r["data"]["result"]["s"]["a"] == "1"

    def test_chart_spec(self):
        r = data_format.data_chart_spec('[{"n":"a","v":3}]', label_col="n", value_cols=["v"])
        assert r["ok"] and r["data"]["labels"] == ["a"] and r["data"]["series"][0]["values"] == [3.0]

    def test_flatten(self):
        r = data_format.data_flatten('{"a":{"b":1}}')
        assert r["ok"] and r["data"]["flat"] == {"a.b": 1}


class TestCalcEnhancements:
    def test_statistics(self):
        r = calc.calc_statistics(numbers=[1, 2, 3, 4])
        d = r["data"]
        assert d["mean"] == 2.5 and d["median"] == 2.5 and d["min"] == 1

    def test_statistics_empty(self):
        r = calc.calc_statistics(numbers=[])
        assert not r["ok"] and r["error"]["code"] == "INVALID_INPUT"

    def test_percent_change(self):
        r = calc.calc_percent_change(100, 120)
        assert r["data"]["percent_change"] == 20.0

    def test_number_format(self):
        assert calc.calc_number_format(1234567.891, style="thousands")["data"]["formatted"] == "1,234,567.89"
        assert calc.calc_number_format(0.25, style="percent")["data"]["formatted"] == "25.00%"

    def test_ratio_zero_denominator(self):
        r = calc.calc_ratio(1, 0)
        assert not r["ok"] and r["error"]["code"] == "UNSUPPORTED"

    def test_compound_interest(self):
        r = calc.calc_compound_interest(1000, 0.05, 2)
        assert r["data"]["final_amount"] == 1102.5

    def test_weighted_average(self):
        r = calc.calc_weighted_average([80, 90], [3, 1])
        assert r["data"]["weighted_average"] == 82.5

    def test_weighted_average_length_mismatch(self):
        r = calc.calc_weighted_average([1, 2], [1])
        assert not r["ok"]

    def test_gcd_lcm(self):
        r = calc.calc_gcd_lcm(12, 18)
        assert r["data"]["gcd"] == 6 and r["data"]["lcm"] == 36

    def test_round_to(self):
        r = calc.calc_round_to(123, 50)
        assert r["data"]["result"] == 100

    def test_unit_convert_area(self):
        r = calc.unit_convert(1, "m2", "ft2")
        assert r["ok"] and r["data"]["category"] == "area"

    def test_unit_convert_cross_category(self):
        r = calc.unit_convert(1, "km", "kg")
        assert not r["ok"] and r["error"]["code"] == "UNSUPPORTED"


class TestNetworkEnhancements:
    def test_status_lookup(self):
        r = network.http_status_lookup(429)
        assert r["ok"] and r["data"]["retryable"] is True and r["data"]["category"] == "4xx"

    def test_status_lookup_unknown(self):
        r = network.http_status_lookup(999)
        assert not r["ok"] and r["error"]["code"] == "NOT_FOUND"

    def test_fetch_url_bad_scheme(self):
        r = network.fetch_url("ftp://x")
        assert not r["ok"] and r["error"]["code"] == "INVALID_INPUT"

    def test_link_check_bad_urls(self):
        r = network.http_link_check(["not-a-url"])
        assert r["ok"] and r["data"]["dead"] == 1

    def test_dns_bad_hostname(self):
        r = network.dns_lookup("bad host!")
        assert not r["ok"] and r["error"]["code"] == "INVALID_INPUT"


class TestFileEnhancements:
    @pytest.fixture()
    def sandbox(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CUSTOMMCP_FS_ROOT", str(tmp_path))
        return tmp_path

    def test_write_append_read(self, sandbox):
        assert fileio.file_write("a/b.txt", "hello")["ok"]
        assert fileio.file_append("a/b.txt", " world")["ok"]
        r = fileio.file_read("a/b.txt")
        assert r["data"]["text"] == "hello world"

    def test_write_overwrite_flag(self, sandbox):
        fileio.file_write("a.txt", "one")
        r = fileio.file_write("a.txt", "two")
        assert r["data"]["overwritten"] is True

    def test_glob(self, sandbox):
        fileio.file_write("x/a.txt", "1")
        fileio.file_write("x/b.md", "2")
        r = fileio.file_glob("**/*.txt")
        assert r["data"]["matches"] == ["x/a.txt"]

    def test_search(self, sandbox):
        fileio.file_write("x/a.txt", "hello\nworld")
        r = fileio.file_search("hello", path="x")
        assert r["data"]["count"] == 1 and r["data"]["hits"][0]["line_number"] == 1

    def test_stat(self, sandbox):
        fileio.file_write("a.txt", "abc\ndef")
        r = fileio.file_stat("a.txt")
        assert r["data"]["lines"] == 2 and r["data"]["is_dir"] is False

    def test_path_traversal_blocked(self, sandbox):
        r = fileio.file_read("../escape.txt")
        assert not r["ok"] and r["error"]["code"] == "INVALID_INPUT"

    def test_missing_file(self, sandbox):
        r = fileio.file_read("nope.txt")
        assert not r["ok"] and r["error"]["code"] == "NOT_FOUND"

    def test_sandbox_disabled(self, monkeypatch):
        monkeypatch.delenv("CUSTOMMCP_FS_ROOT", raising=False)
        r = fileio.file_list(".")
        assert not r["ok"] and r["error"]["code"] == "UNSUPPORTED"


class TestCodeEnhancements:
    def test_semver(self):
        assert code_assist.code_semver("1.2.0", "1.10.0")["data"]["comparison"] == -1
        assert code_assist.code_semver("2.0.0", "2.0.0")["data"]["comparison"] == 0

    def test_semver_prerelease(self):
        assert code_assist.code_semver("1.0.0-alpha", "1.0.0")["data"]["comparison"] == -1

    def test_semver_invalid(self):
        r = code_assist.code_semver("abc", "1.0.0")
        assert not r["ok"] and r["error"]["code"] == "INVALID_INPUT"

    def test_stacktrace_python(self):
        trace = 'Traceback (most recent call last):\n  File "a.py", line 3, in f'
        r = code_assist.code_stacktrace_parse(trace)
        assert r["ok"] and r["data"]["language"] == "python" and r["data"]["frames"][0]["line"] == 3

    def test_diff_stat(self):
        r = code_assist.code_diff_stat("a\nb", "a\nc")
        assert r["data"]["added_lines"] == 1 and r["data"]["removed_lines"] == 1

    def test_sql_format(self):
        r = code_assist.code_sql_format("select a from b where c=1")
        assert r["ok"] and "SELECT" in r["data"]["sql"] and "FROM" in r["data"]["sql"]

    def test_json_format_sort_keys(self):
        r = code_assist.code_json_format('{"b":1,"a":2}', mode="sort_keys")
        assert r["data"]["result"].index('"a"') < r["data"]["result"].index('"b"')

    def test_json_format_invalid(self):
        r = code_assist.code_json_format("{oops")
        assert not r["ok"] and r["error"]["code"] == "INVALID_INPUT"

    def test_toc(self):
        r = code_assist.code_toc("# A\n## B")
        assert r["ok"] and len(r["data"]["entries"]) == 2 and "#a" in r["data"]["toc"]

    def test_regex_test_replacement_preview(self):
        r = code_assist.regex_test(r"(\d+)", "ab12", replacement=r"<\1>")
        assert r["ok"] and r["data"]["replacement_preview"] == "ab<12>"
