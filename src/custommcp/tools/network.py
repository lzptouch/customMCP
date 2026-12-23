"""网络域工具（P1，external 标签）。仅 GET 拉取与 DNS 查询；有出站白名单与体积上限。"""

from __future__ import annotations

import os
import re
import socket

from ..errors import ErrCode, fail, ok

_MAX_FETCH_BYTES = 1_000_000
_FETCH_TIMEOUT = 15.0
_DNS_TIMEOUT = 10.0


def _allowlist() -> set[str] | None:
    raw = os.environ.get("CUSTOMMCP_FETCH_ALLOWLIST", "").strip()
    if not raw:
        return None
    return {d.strip().lower() for d in raw.split(",") if d.strip()}


def _strip_html(html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    import html as html_mod
    text = html_mod.unescape(text)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def fetch_url(url: str, max_chars: int = 20_000) -> dict:
    """GET 拉取 URL 并抽取正文（HTML 去标签）。仅 GET、有体积与超时上限，可通过 CUSTOMMCP_FETCH_ALLOWLIST 配置允许域名。

    Args:
        url: http(s) URL。
        max_chars: 返回正文最大字符数（上限 200000）。
    """
    if not isinstance(url, str) or not url.strip():
        return fail(ErrCode.INVALID_INPUT, "url 不能为空")
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        return fail(ErrCode.INVALID_INPUT, "仅支持 http/https URL")

    from urllib.parse import urlparse
    host = (urlparse(url).hostname or "").lower()
    allow = _allowlist()
    if allow is not None and host not in allow and not any(host.endswith("." + d) for d in allow):
        return fail(ErrCode.UNSUPPORTED, f"主机 {host} 不在出站白名单内")

    try:
        import httpx2 as httpx
        with httpx.Client(timeout=_FETCH_TIMEOUT, follow_redirects=True) as c:
            resp = c.get(url, headers={"User-Agent": "CustomMCP/0.1"})
        content_type = resp.headers.get("content-type", "")
        raw = resp.content[:_MAX_FETCH_BYTES]
        text = raw.decode("utf-8", errors="replace")
        if "html" in content_type.lower():
            text = _strip_html(text)
    except Exception as e:
        return fail(ErrCode.INTERNAL, f"抓取失败: {type(e).__name__}: {e}", retryable=True)

    max_chars = max(200, min(max_chars, 200_000))
    truncated = len(text) > max_chars
    return ok({
        "url": str(resp.url),
        "status_code": resp.status_code,
        "content_type": content_type,
        "text": text[:max_chars],
        "truncated": truncated,
    })


def dns_lookup(hostname: str) -> dict:
    """DNS 正向解析：返回地址族与去重后的 IP 列表。

    Args:
        hostname: 域名，如 example.com。
    """
    if not isinstance(hostname, str) or not hostname.strip():
        return fail(ErrCode.INVALID_INPUT, "hostname 不能为空")
    hostname = hostname.strip().rstrip(".")
    if len(hostname) > 253 or not re.fullmatch(r"[a-zA-Z0-9.\-]+", hostname):
        return fail(ErrCode.INVALID_INPUT, "hostname 含非法字符")
    socket.setdefaulttimeout(_DNS_TIMEOUT)
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as e:
        return fail(ErrCode.NOT_FOUND, f"解析失败: {e}", retryable=True)
    v4 = sorted({i[4][0] for i in infos if i[0] == socket.AF_INET})
    v6 = sorted({i[4][0] for i in infos if i[0] == socket.AF_INET6})
    return ok({"hostname": hostname, "ipv4": v4, "ipv6": v6})
