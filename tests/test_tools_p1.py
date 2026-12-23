"""P1/P2 工具单元测试：数据格式、计算、网络、文件沙箱、代码辅助。"""

import pytest

from custommcp.tools import calc, code_assist, data_format, fileio, network


class TestDataFormat:
    def test_csv_preview(self):
        r = data_format.data_csv_preview("name,age\n张三,30\n李四,25\n")
        assert r["ok"]
        d = r["data"]
        assert d["column_count"] == 2 and d["row_count"] == 2
        assert d["columns"][1]["inferred_type"] == "int"
        assert d["columns"][1]["min"] == 25

    def test_csv_ragged(self):
        r = data_format.data_csv_preview("a,b\n1,2\n3\n")
        assert r["ok"] and r["data"]["ragged_rows"] is True

    def test_json_to_yaml(self):
        r = data_format.data_format_convert('{"a": 1}', from_format="json", to_format="yaml")
        assert r["ok"] and "a: 1" in r["data"]["result"]

    def test_yaml_to_csv(self):
        r = data_format.data_format_convert("- {name: 张, age: 3}", from_format="yaml", to_format="csv")
        assert r["ok"] and "name,age" in r["data"]["result"]

    def test_convert_bad_source(self):
        r = data_format.data_format_convert("{oops", from_format="json", to_format="yaml")
        assert not r["ok"]

    def test_markdown_table(self):
        r = data_format.markdown_table_render('[{"a": 1, "b": "x|y"}, {"a": 2, "b": "z"}]')
        assert r["ok"]
        md = r["data"]["markdown"]
        assert "| a | b |" in md and "x\\verty" in md


class TestCalc:
    def test_basic(self):
        r = calc.calc_eval("(3 + 4) * sqrt(16)")
        assert r["ok"] and r["data"]["result"] == 28

    def test_funcs(self):
        r = calc.calc_eval("max(1, 5, 3) + floor(2.7)")
        assert r["ok"] and r["data"]["result"] == 7

    def test_reject_nasty(self):
        for expr in ["__import__('os')", "open('/etc/passwd')", "[1].__class__", "2 ** 99999"]:
            r = calc.calc_eval(expr)
            assert not r["ok"], expr

    def test_unit_length(self):
        r = calc.unit_convert(1, "km", "m")
        assert r["ok"] and r["data"]["result"] == pytest.approx(1000)

    def test_unit_temperature(self):
        r = calc.unit_convert(100, "C", "F")
        assert r["ok"] and r["data"]["result"] == pytest.approx(212)

    def test_unit_cross_category(self):
        r = calc.unit_convert(1, "m", "kg")
        assert not r["ok"]


class TestNetwork:
    def test_dns_localhost(self):
        r = network.dns_lookup("localhost")
        assert r["ok"] and "127.0.0.1" in r["data"]["ipv4"]

    def test_dns_bad_host(self):
        r = network.dns_lookup("nonexistent.invalid.")
        assert not r["ok"]

    def test_fetch_allowlist_blocks(self, monkeypatch):
        monkeypatch.setenv("CUSTOMMCP_FETCH_ALLOWLIST", "example.com")
        r = network.fetch_url("https://evil.com/x")
        assert not r["ok"] and r["error"]["code"] == "UNSUPPORTED"

    def test_fetch_rejects_non_http(self):
        r = network.fetch_url("ftp://x")
        assert not r["ok"]


class TestFileSandbox:
    @pytest.fixture(autouse=True)
    def _sandbox(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CUSTOMMCP_FS_ROOT", str(tmp_path))
        self.root = tmp_path

    def test_write_read_list_roundtrip(self):
        w = fileio.file_write("docs/a.txt", "hello")
        assert w["ok"]
        r = fileio.file_read("docs/a.txt")
        assert r["ok"] and r["data"]["text"] == "hello"
        lst = fileio.file_list(".")
        assert lst["ok"] and lst["data"]["entries"][0]["path"] == "docs"

    def test_traversal_blocked(self):
        r = fileio.file_read("../outside.txt")
        assert not r["ok"]
        r2 = fileio.file_read("..")
        assert not r2["ok"] or all(".." not in e["path"] for e in r2.get("data", {}).get("entries", []))

    def test_absolute_blocked(self):
        r = fileio.file_read("/etc/passwd")
        assert not r["ok"]

    def test_disabled_without_root(self, monkeypatch):
        monkeypatch.delenv("CUSTOMMCP_FS_ROOT")
        r = fileio.file_read("a.txt")
        assert not r["ok"] and r["error"]["code"] == "UNSUPPORTED"


class TestCodeAssist:
    def test_regex_groups(self):
        r = code_assist.regex_test(r"(\d+)-(\d+)", "订单 12-34 与 56-78", flags="i")
        assert r["ok"] and r["data"]["match_count"] == 2
        assert r["data"]["matches"][0]["groups"] == ["12", "34"]

    def test_regex_invalid(self):
        r = code_assist.regex_test("(", "x")
        assert not r["ok"]

    def test_cron_workday(self):
        # 2026-12-24 是周四；base 取当天 00:00 UTC 附近，验证 9:00 工作日触发
        r = code_assist.cron_parse("0 9 * * 1-5", count=3, base_ts=1769116800, tz="UTC")
        assert r["ok"] and len(r["data"]["next_triggers"]) == 3

    def test_cron_bad(self):
        r = code_assist.cron_parse("99 * * * *")
        assert not r["ok"]

    def test_uuid(self):
        r = code_assist.uuid_generate(count=2)
        assert r["ok"] and len(set(r["data"]["uuids"])) == 2

    def test_lorem_seed_reproducible(self):
        a = code_assist.lorem_generate(words=30, seed="x")
        b = code_assist.lorem_generate(words=30, seed="x")
        assert a["ok"] and a["data"]["text"] == b["data"]["text"]
