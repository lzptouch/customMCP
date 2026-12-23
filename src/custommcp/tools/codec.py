"""编码、摘要与校验域工具（P0）。纯本地计算，幂等。"""

from __future__ import annotations

import base64
import binascii
import hashlib
import urllib.parse

import jsonschema

from ..errors import ErrCode, fail, ok

_MAX_CODEC_INPUT = 1_000_000

_HASH_ALGOS = ["md5", "sha1", "sha256", "sha512", "blake2b"]


def _check(data: str) -> dict | None:
    if not isinstance(data, str):
        return fail(ErrCode.INVALID_INPUT, "data 必须是字符串")
    if len(data) > _MAX_CODEC_INPUT:
        return fail(ErrCode.TOO_LARGE, f"输入超过 {_MAX_CODEC_INPUT} 字符上限")
    return None


def codec_convert(data: str, direction: str = "encode", codec: str = "base64") -> dict:
    """编码/解码转换。codec: base64 | hex | url | punycode。

    Args:
        data: 待转换字符串。
        direction: encode | decode。
        codec: base64 | hex | url | punycode。
    """
    err = _check(data)
    if err:
        return err
    try:
        raw = data.encode("utf-8")
        if codec == "base64":
            out = base64.b64encode(raw).decode() if direction == "encode" else base64.b64decode(raw, validate=True).decode()
        elif codec == "hex":
            out = raw.hex() if direction == "encode" else bytes.fromhex(data).decode()
        elif codec == "url":
            out = urllib.parse.quote(data) if direction == "encode" else urllib.parse.unquote(data)
        elif codec == "punycode":
            out = raw.decode("ascii").encode("punycode").decode() if direction == "encode" else raw.decode("punycode")
        else:
            return fail(ErrCode.UNSUPPORTED, f"不支持的 codec: {codec}")
    except (binascii.Error, ValueError, UnicodeDecodeError) as e:
        return fail(ErrCode.INVALID_INPUT, f"转换失败: {e}", retryable=False)
    return ok({"result": out, "codec": codec, "direction": direction})


def hash_compute(data: str, algorithm: str = "sha256") -> dict:
    """计算字符串摘要。

    Args:
        data: 待摘要字符串。
        algorithm: md5 | sha1 | sha256 | sha512 | blake2b。
    """
    err = _check(data)
    if err:
        return err
    if algorithm not in _HASH_ALGOS:
        return fail(ErrCode.UNSUPPORTED, f"不支持的算法: {algorithm}，可选 {', '.join(_HASH_ALGOS)}")
    h = hashlib.new(algorithm)
    h.update(data.encode("utf-8"))
    return ok({"algorithm": algorithm, "hex_digest": h.hexdigest()})


def json_schema_validate(document: str, schema: str) -> dict:
    """按 JSON Schema 校验 JSON 文档。

    Args:
        document: JSON 文档字符串。
        schema: JSON Schema 字符串（draft 2020-12 子集）。
    """
    import json

    try:
        doc = json.loads(document)
    except json.JSONDecodeError as e:
        return fail(ErrCode.INVALID_INPUT, f"document 不是合法 JSON: {e}")
    try:
        sch = json.loads(schema)
    except json.JSONDecodeError as e:
        return fail(ErrCode.INVALID_INPUT, f"schema 不是合法 JSON: {e}")
    try:
        jsonschema.validate(instance=doc, schema=sch)
    except jsonschema.ValidationError as e:
        return ok({"valid": False, "error": f"{e.json_path}: {e.message}"})
    except jsonschema.SchemaError as e:
        return fail(ErrCode.INVALID_INPUT, f"schema 非法: {e.message}")
    return ok({"valid": True})
