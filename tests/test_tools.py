"""工具函数单元测试：每个 P0 工具的核心路径与错误路径。"""

from custommcp.tools import codec, text, time_utils


class TestTextTools:
    def test_truncate_short_text(self):
        r = text.text_truncate("hello", max_chars=10)
        assert r["ok"] and r["data"]["truncated"] is False

    def test_truncate_long_text(self):
        r = text.text_truncate("abcdef", max_chars=3)
        assert r["ok"] and r["data"]["truncated"] is True
        assert r["data"]["text"] == "abc…"

    def test_split_length(self):
        r = text.text_split("abcdefghij", mode="length", size=4)
        assert r["ok"] and r["data"]["count"] == 3

    def test_split_paragraph(self):
        r = text.text_split("第一段。\n\n第二段。", mode="paragraph")
        assert r["ok"] and r["data"]["chunks"] == ["第一段。", "第二段。"]

    def test_split_bad_mode(self):
        r = text.text_split("x", mode="nope")
        assert not r["ok"] and r["error"]["code"] == "UNSUPPORTED"

    def test_normalize_full_width(self):
        r = text.text_normalize("Ｈｅｌｌｏ，　Ｗｏｒｌｄ！")
        assert r["ok"] and r["data"]["text"] == "Hello, World!"

    def test_diff(self):
        r = text.text_diff("a\nb", "a\nc")
        assert r["ok"] and "-b" in r["data"]["diff"] and "+c" in r["data"]["diff"]

    def test_count(self):
        r = text.text_count("你好abc\n世界")
        assert r["ok"] and r["data"]["cjk_chars"] == 4 and r["data"]["lines"] == 2


class TestTimeTools:
    def test_now(self):
        r = time_utils.time_now(tz="Asia/Shanghai")
        assert r["ok"] and r["data"]["unix_ts"] > 0

    def test_bad_tz(self):
        r = time_utils.time_now(tz="Mars/Olympus")
        assert not r["ok"] and r["error"]["code"] == "INVALID_INPUT"

    def test_convert(self):
        r = time_utils.time_convert(ts=0, to_tz="Asia/Shanghai")
        assert r["ok"] and r["data"]["datetime"].startswith("1970-01-01T08:00:00")

    def test_format(self):
        r = time_utils.time_format(ts=1700000000, tz="UTC", fmt="%Y-%m-%d")
        assert r["ok"] and r["data"]["formatted"] == "2023-11-14"

    def test_add_days(self):
        r = time_utils.time_add_days(ts=1700000000, days=1, tz="UTC")
        assert r["ok"] and r["data"]["unix_ts"] == 1700086400


class TestCodecTools:
    def test_base64_roundtrip(self):
        enc = codec.codec_convert("hello", direction="encode", codec="base64")
        assert enc["ok"] and enc["data"]["result"] == "aGVsbG8="
        dec = codec.codec_convert("aGVsbG8=", direction="decode", codec="base64")
        assert dec["ok"] and dec["data"]["result"] == "hello"

    def test_bad_base64(self):
        r = codec.codec_convert("!!!", direction="decode", codec="base64")
        assert not r["ok"]

    def test_hash(self):
        r = codec.hash_compute("abc", algorithm="sha256")
        assert r["ok"] and r["data"]["hex_digest"] == (
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        )

    def test_bad_algo(self):
        r = codec.hash_compute("x", algorithm="sha999")
        assert not r["ok"] and r["error"]["code"] == "UNSUPPORTED"

    def test_json_schema_valid(self):
        r = codec.json_schema_validate('{"a": 1}', '{"type": "object", "required": ["a"]}')
        assert r["ok"] and r["data"]["valid"] is True

    def test_json_schema_invalid(self):
        r = codec.json_schema_validate('{"b": 1}', '{"type": "object", "required": ["a"]}')
        assert r["ok"] and r["data"]["valid"] is False
