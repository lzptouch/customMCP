"""编码、摘要与校验域工具（9 个）。纯本地计算，幂等，无外部副作用。"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import urllib.parse
from typing import Annotated, Literal

import jsonschema
from pydantic import Field

from ..errors import ErrCode, fail, ok
from ..schemas import ToolResult

_MAX_CODEC_INPUT = 1_000_000

_Codec = Literal["base64", "base64url", "hex", "url", "punycode"]
_Direction = Literal["encode", "decode"]
_HashAlgo = Literal["md5", "sha1", "sha256", "sha512", "blake2b"]

_HASH_ALGOS = ["md5", "sha1", "sha256", "sha512", "blake2b"]


def _check(data: str) -> ToolResult | None:
    if not isinstance(data, str):
        return fail(ErrCode.INVALID_INPUT, "data 必须是字符串")
    if len(data) > _MAX_CODEC_INPUT:
        return fail(ErrCode.TOO_LARGE, f"输入超过 {_MAX_CODEC_INPUT} 字符上限")
    return None


def codec_convert(
    data: Annotated[str, Field(description="待转换字符串（编码时按 UTF-8 处理）")],
    direction: Annotated[_Direction, Field(description="encode=编码、decode=解码；默认 encode")] = "encode",
    codec: Annotated[_Codec, Field(description="编解码格式：base64/base64url/hex/url/punycode；默认 base64")] = "base64",
) -> ToolResult:
    """做 base64 / base64url / hex / URL / punycode 编解码。

    【何时使用】传输二进制片段、生成 data URI、把 URL 参数转义、把国际化域名转 ASCII。
    【何时不用】需要摘要（不可逆）请用 hash_compute；需要拼装完整 URL 请用 codec_url_build。
    【输入口径】base64 解码要求合法 padding 且为标准字母表（base64url 用 -_ 字母表）；hex 解码要求偶数长度；url 为百分号编码；punycode 仅支持 ASCII 域字符串。
    【输出结构】ok=true -> data={result: string, codec, direction}；ok=false -> error.code ∈ {INVALID_INPUT, UNSUPPORTED, TOO_LARGE}。
    【限制】只处理文本，不处理二进制文件；base64url 解码会自动兼容标准 base64；幂等。
    【示例】{"data": "hello", "codec": "base64"} -> result="aGVsbG8="
    """
    err = _check(data)
    if err:
        return err
    try:
        raw = data.encode("utf-8")
        if codec == "base64":
            out = base64.b64encode(raw).decode() if direction == "encode" else base64.b64decode(raw, validate=True).decode()
        elif codec == "base64url":
            if direction == "encode":
                out = base64.urlsafe_b64encode(raw).decode().rstrip("=")
            else:
                padded = data + "=" * (-len(data) % 4)
                out = base64.urlsafe_b64decode(padded.encode()).decode()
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


def hash_compute(
    data: Annotated[str, Field(description="待摘要字符串（按 UTF-8 编码后计算）")],
    algorithm: Annotated[_HashAlgo, Field(description="摘要算法：md5/sha1/sha256/sha512/blake2b；默认 sha256")] = "sha256",
) -> ToolResult:
    """计算字符串摘要（哈希）。

    【何时使用】生成内容指纹做去重/校验；缓存键；比对文件版本；对账时生成校验值。
    【何时不用】需要密码哈希请用 bcrypt/argon2（不可逆加盐）；需要可逆编码请用 codec_convert。
    【输入口径】按 UTF-8 编码后计算；blake2b 默认 64 字节摘要；输出为小写十六进制。
    【输出结构】ok=true -> data={algorithm, hex_digest, length}；ok=false -> error.code ∈ {INVALID_INPUT, UNSUPPORTED, TOO_LARGE}。
    【限制】md5/sha1 已不安全，仅用于兼容性校验；不处理文件二进制（仅文本）；幂等。
    【示例】{"data": "hello", "algorithm": "sha256"} -> hex_digest="2cf24dba..."
    """
    err = _check(data)
    if err:
        return err
    if algorithm not in _HASH_ALGOS:
        return fail(ErrCode.UNSUPPORTED, f"不支持的算法: {algorithm}，可选 {', '.join(_HASH_ALGOS)}")
    h = hashlib.new(algorithm)
    h.update(data.encode("utf-8"))
    return ok({"algorithm": algorithm, "hex_digest": h.hexdigest(), "length": h.digest_size})


def json_schema_validate(
    document: Annotated[str, Field(description="待校验的 JSON 文档字符串")],
    schema: Annotated[str, Field(description="JSON Schema 字符串（draft 2020-12 子集）")],
) -> ToolResult:
    """用 JSON Schema 校验 JSON 文档。

    【何时使用】校验接口返回/配置文件/LLM 输出的结构合法性；给 schema 补字段校验。
    【何时不用】只想看结构不校验请用 data_json_query；校验跨文档差异请用 data_json_diff。
    【输入口径】document 与 schema 都是 JSON 文本；schema 支持 draft 2020-12 常用关键字（type/properties/required/items/enum/minimum/pattern 等）。
    【输出结构】ok=true -> data={valid: bool, error: string|null}（校验不通过时 valid=false 且 ok 仍为 true，属业务结论不是错误）；ok=false -> error.code=INVALID_INPUT（文档或 schema 非法 JSON / schema 本身不合法）。
    【限制】不校验远程 $ref；不提供自动修复；幂等。
    【示例】{"document": "{\\"a\\":1}", "schema": "{\\"type\\":\\"object\\"}"} -> valid=true
    """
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
    return ok({"valid": True, "error": None})


def codec_base32(
    data: Annotated[str, Field(description="待编码/解码字符串")],
    direction: Annotated[_Direction, Field(description="encode=编码、decode=解码；默认 encode")] = "encode",
) -> ToolResult:
    """base32 编解码（RFC 4648，常用于文件名短码与一次性口令）。

    【何时使用】生成短而大小写安全的标识符；对接只接受 base32 的协议；把 base32 还原回原文。
    【何时不用】普通文本编码用 codec_convert(base64)；哈希请用 hash_compute。
    【输入口径】标准 base32 字母表 A-Z2-7，编码时自动补 =；解码时忽略大小写并接受缺失 padding。
    【输出结构】ok=true -> data={result, codec="base32", direction}；ok=false -> error.code ∈ {INVALID_INPUT, TOO_LARGE}。
    【限制】编码体积约为原文的 1.6 倍；仅文本；幂等。
    【示例】{"data": "hello"} -> result="NBSWY3DP"
    """
    err = _check(data)
    if err:
        return err
    try:
        if direction == "encode":
            out = base64.b32encode(data.encode("utf-8")).decode()
        else:
            padded = data.upper() + "=" * (-len(data) % 8)
            out = base64.b32decode(padded.encode()).decode("utf-8")
    except (binascii.Error, ValueError, UnicodeDecodeError) as e:
        return fail(ErrCode.INVALID_INPUT, f"base32 转换失败: {e}")
    return ok({"result": out, "codec": "base32", "direction": direction})


def codec_jwt_decode(
    token: Annotated[str, Field(description="JWT 字符串（三段以 . 分隔）")],
    verify_signature: Annotated[bool, Field(description="是否校验签名（需要提供 secret 或公钥）；默认 false，只解析不验证")] = False,
    secret: Annotated[str, Field(description="HMAC 密钥（HS256/384/512 时必填）")] = "",
) -> ToolResult:
    """解析 JWT（JSON Web Token）的头部与载荷。

    【何时使用】排查鉴权问题、读取 token 中的用户与权限声明、检查过期时间（exp/iat）。
    【何时不用】需要完整 OAuth 流程请用专门的鉴权服务；RS256 需要公钥且本工具仅支持 HMAC 校验。
    【输入口径】token 为紧凑序列化的三段 JWT；默认只解码不验签（verify_signature=false）；verify_signature=true 时必须提供 secret（仅 HS* 算法）。
    【输出结构】ok=true -> data={header: object, payload: object, signature_valid: bool|null, expires_at: string|null, expired: bool|null}；ok=false -> error.code=INVALID_INPUT（格式错/签名不匹配）。
    【限制】不校验 iss/aud；非 HMAC 算法无法验签；幂等。
    【示例】{"token": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.sig"} -> payload.sub="1"
    """
    if not isinstance(token, str) or not token.strip():
        return fail(ErrCode.INVALID_INPUT, "token 不能为空")
    parts = token.strip().split(".")
    if len(parts) != 3:
        return fail(ErrCode.INVALID_INPUT, "JWT 必须是 header.payload.signature 三段")
    try:
        header_b = base64.urlsafe_b64decode(parts[0] + "=" * (-len(parts[0]) % 4))
        payload_b = base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4))
        header = json.loads(header_b)
        payload = json.loads(payload_b)
    except (binascii.Error, ValueError, UnicodeDecodeError) as e:
        return fail(ErrCode.INVALID_INPUT, f"JWT 解析失败: {e}")
    data: dict = {"header": header, "payload": payload, "signature_valid": None}
    exp = payload.get("exp")
    if isinstance(exp, (int, float)):
        from datetime import datetime, timezone
        expires = datetime.fromtimestamp(exp, timezone.utc)
        data["expires_at"] = expires.isoformat()
        data["expired"] = expires.timestamp() < datetime.now(timezone.utc).timestamp()
    else:
        data["expires_at"] = None
        data["expired"] = None
    if verify_signature:
        if not secret:
            return fail(ErrCode.INVALID_INPUT, "verify_signature=true 时必须提供 secret")
        alg = str(header.get("alg", ""))
        if not alg.upper().startswith("HS"):
            return fail(ErrCode.UNSUPPORTED, f"仅支持 HMAC 算法验签，当前 alg={alg}")
        digest = {"HS256": hashlib.sha256, "HS384": hashlib.sha384, "HS512": hashlib.sha512}.get(alg.upper())
        if digest is None:
            return fail(ErrCode.UNSUPPORTED, f"不支持的算法: {alg}")
        signing_input = f"{parts[0]}.{parts[1]}".encode()
        expected = base64.urlsafe_b64encode(digest(secret.encode()).digest()).decode().rstrip("=")
        data["signature_valid"] = expected == parts[2]
        if not data["signature_valid"]:
            return fail(ErrCode.INVALID_INPUT, "签名校验失败")
    return ok(data)


def codec_url_build(
    base_url: Annotated[str, Field(description="基础 URL，如 https://api.example.com/v1/items")],
    params: Annotated[dict[str, str] | None, Field(description="查询参数键值对，如 {\"q\": \"机器学习\"}；默认为空")] = None,
    sort_params: Annotated[bool, Field(description="是否按键排序参数（便于生成可复现的签名串）；默认 false")] = False,
    fragment: Annotated[str, Field(description="锚点部分（不含 #）；默认空")] = "",
) -> ToolResult:
    """拼装带查询参数的 URL。

    【何时使用】构造 API 请求地址；生成可复现的签名串/短链参数；把中文参数正确编码。
    【何时不用】需要解析已有 URL 请用 codec_url_parse；需要签名请自行用密钥算法（本工具不加密）。
    【输入口径】参数值按 UTF-8 百分号编码（空格编码为 %20）；sort_params=true 时按键名排序；已有查询串会被覆盖。
    【输出结构】ok=true -> data={url: string, params: object}；ok=false -> error.code=INVALID_INPUT（base_url 非 http(s)/含非法字符）。
    【限制】不生成签名参数；不处理数组/嵌套结构（值必须是字符串）；幂等。
    【示例】{"base_url": "https://x.dev/s", "params": {"a": "1"}} -> url="https://x.dev/s?a=1"
    """
    if not isinstance(base_url, str) or not base_url.strip():
        return fail(ErrCode.INVALID_INPUT, "base_url 不能为空")
    if not base_url.startswith(("http://", "https://")):
        return fail(ErrCode.INVALID_INPUT, "base_url 必须以 http:// 或 https:// 开头")
    items = list((params or {}).items())
    if sort_params:
        items.sort(key=lambda kv: kv[0])
    query = urllib.parse.urlencode(items, quote_via=urllib.parse.quote)
    url = base_url.strip() + (f"?{query}" if query else "")
    if fragment:
        url += "#" + urllib.parse.quote(fragment)
    return ok({"url": url, "params": dict(items)})


def codec_url_parse(
    url: Annotated[str, Field(description="待解析的 URL")],
    decode_values: Annotated[bool, Field(description="是否把查询参数值解码回原文；默认 true")] = True,
) -> ToolResult:
    """解析 URL 的组成部分与查询参数。

    【何时使用】从日志/邮件里提取链接与参数；检查链接指向哪里（域名、路径）；拆解短链。
    【何时不用】需要访问链接内容请用 fetch_url 或 http_request。
    【输入口径】url 需含协议；query 按 & 拆分，重复键保留为数组；decode_values=true 时对值做百分号解码。
    【输出结构】ok=true -> data={scheme, host, port, path, query: object, params: object, fragment}；ok=false -> error.code=INVALID_INPUT（URL 非法/缺协议）。
    【限制】不解析相对 URL；不跟随重定向；幂等。
    【示例】{"url": "https://a.dev/p?x=1"} -> host="a.dev", params={"x":"1"}
    """
    if not isinstance(url, str) or not url.strip():
        return fail(ErrCode.INVALID_INPUT, "url 不能为空")
    parsed = urllib.parse.urlparse(url.strip())
    if not parsed.scheme or not parsed.netloc:
        return fail(ErrCode.INVALID_INPUT, f"URL 非法（需含协议与主机）: {url!r}")
    raw_qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    params: dict[str, object] = {}
    for k, vals in raw_qs.items():
        params[k] = vals[0] if len(vals) == 1 else vals
    if not decode_values:
        params = {k: urllib.parse.quote(str(v)) for k, v in params.items()}
    return ok({
        "scheme": parsed.scheme,
        "host": parsed.hostname,
        "port": parsed.port,
        "path": parsed.path,
        "query": parsed.query,
        "params": params,
        "fragment": parsed.fragment,
    })


def codec_unicode_escape(
    text: Annotated[str, Field(description="待处理的文本")],
    direction: Annotated[Literal["escape", "unescape"], Field(description="escape=转成 \\uXXXX、unescape=还原为字符；默认 escape")] = "escape",
    keep_ascii: Annotated[bool, Field(description="escape 时是否保留 ASCII 字符不转义；默认 true")] = True,
) -> ToolResult:
    r"""Unicode 转义与还原（\uXXXX / \UXXXXXXXX）。

    【何时使用】把中文/emoji 转成 ASCII 安全形式用于 URL、日志、邮件头；还原被转义的内容。
    【何时不用】JSON 序列化请用 json.dumps；HTML 转义请用 HTML 库。
    【输入口径】escape 对非 ASCII 字符输出 \uXXXX（超过 BMP 用 \UXXXXXXXX）；unescape 解析 \u/\U/\x 转义。
    【输出结构】ok=true -> data={result, direction}；ok=false -> error.code ∈ {INVALID_INPUT, TOO_LARGE}。
    【限制】不处理 \N{名称} 形式；unescape 遇到非法转义保留原样；幂等。
    【示例】{"text": "中"} -> result="\\u4e2d"
    """
    err = _check(text)
    if err:
        return err
    if direction == "escape":
        out = "".join(
            ch if (keep_ascii and ord(ch) < 128) else
            (f"\\u{ord(ch):04x}" if ord(ch) <= 0xFFFF else f"\\U{ord(ch):08x}")
            for ch in text
        )
    elif direction == "unescape":
        import re as _re
        out = _re.sub(r"\\u([0-9a-fA-F]{4})|\\U([0-9a-fA-F]{8})|\\x([0-9a-fA-F]{2})",
                     lambda m: chr(int(m.group(1) or m.group(2) or m.group(3), 16)), text)
    else:
        return fail(ErrCode.UNSUPPORTED, f"不支持的 direction: {direction}")
    return ok({"result": out, "direction": direction})
