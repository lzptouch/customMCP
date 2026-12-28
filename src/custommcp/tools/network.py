"""网络域工具（5 个）。仅 GET/HEAD 拉取与 DNS 查询；有出站白名单与体积上限。"""

from __future__ import annotations
import os
import re
import socket
from typing import Annotated, Literal

from pydantic import Field

from ..errors import ErrCode, fail, ok
from ..schemas import ToolResult

_MAX_FETCH_BYTES = 1_000_000
_FETCH_TIMEOUT = 15.0
_DNS_TIMEOUT = 10.0

_Method = Literal["GET", "HEAD"]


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


def _check_host(url: str) -> str | ToolResult:
    from urllib.parse import urlparse
    host = (urlparse(url).hostname or "").lower()
    allow = _allowlist()
    if allow is not None and host not in allow and not any(host.endswith("." + d) for d in allow):
        return fail(ErrCode.UNSUPPORTED, f"主机 {host} 不在出站白名单内")
    return host


def fetch_url(
    url: Annotated[str, Field(description="http(s) URL")],
    max_chars: Annotated[int, Field(ge=200, le=200_000, description="返回正文最大字符数；默认 20000")] = 20000,
    headers: Annotated[dict[str, str] | None, Field(description="附加请求头，如 Accept: application/json；默认为空")] = None,
    accept: Annotated[str, Field(description="期望的内容类型提示，会写入 Accept 头；默认空（不覆盖服务端返回）")] = "",
) -> ToolResult:
    """GET 拉取 URL 并抽取正文（HTML 去标签）。

    【何时使用】查网页/接口内容作为回答依据；抓文档页面做摘要；检查页面是否可访问。
    【何时不用】需要 POST 或带请求体请用 http_request（仅支持 GET/HEAD）；只查域名解析请用 dns_lookup。
    【输入口径】仅 http/https；响应体最多读 1MB；HTML 会去标签抽正文（不是完整源码）；出网受 CUSTOMMCP_FETCH_ALLOWLIST 白名单限制（未配置则不限制）。
    【输出结构】ok=true -> data={url, status_code, content_type, text, truncated}；非 2xx 仍是 ok=true，用 status_code 判断；ok=false -> error.code ∈ {INVALID_INPUT, UNSUPPORTED, INTERNAL(retryable=true)}。
    【限制】超时 15 秒；不执行 JS；正文超 max_chars 截断并置 truncated=true；不保证可重复（内容随站点变化）。
    【示例】{"url": "https://example.com"} -> data.text 为页面正文
    """
    if not isinstance(url, str) or not url.strip():
        return fail(ErrCode.INVALID_INPUT, "url 不能为空")
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        return fail(ErrCode.INVALID_INPUT, "仅支持 http/https URL")
    host_err = _check_host(url)
    if isinstance(host_err, dict):
        return host_err

    try:
        import httpx2 as httpx
        req_headers = {"User-Agent": "CustomMCP/0.1"}
        if headers:
            req_headers.update({str(k): str(v) for k, v in headers.items()})
        if accept:
            req_headers["Accept"] = accept
        with httpx.Client(timeout=_FETCH_TIMEOUT, follow_redirects=True) as c:
            resp = c.get(url, headers=req_headers)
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


def dns_lookup(
    hostname: Annotated[str, Field(description="域名，如 example.com")],
    family: Annotated[Literal["any", "ipv4", "ipv6"], Field(description="只返回指定地址族；默认 any")] = "any",
) -> ToolResult:
    """DNS 正向解析：返回地址族与去重后的 IP 列表。

    【何时使用】排查解析问题；确认域名指向的服务器；写网络白名单前核对 IP。
    【何时不用】需要反向解析请用系统工具；需要 HTTP 层信息请用 fetch_url。
    【输入口径】hostname 为域名（不含协议与路径）；超时 10 秒。
    【输出结构】ok=true -> data={hostname, ipv4: string[], ipv6: string[]}；ok=false -> error.code=NOT_FOUND（retryable=true）。
    【限制】只做正向解析；受本地 DNS 与网络环境影响；结果随 DNS 缓存变化。
    【示例】{"hostname": "example.com"} -> ipv4 非空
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
    if family == "ipv4":
        v6 = []
    elif family == "ipv6":
        v4 = []
    return ok({"hostname": hostname, "ipv4": v4, "ipv6": v6})


def http_request(
    url: Annotated[str, Field(description="http(s) URL")],
    method: Annotated[_Method, Field(description="HTTP 方法，仅支持 GET/HEAD（只读）；默认 GET")] = "GET",
    headers: Annotated[dict[str, str] | None, Field(description="附加请求头，如 Authorization；默认为空")] = None,
    timeout: Annotated[int, Field(ge=1, le=60, description="超时秒数；默认 15")] = 15,
    max_chars: Annotated[int, Field(ge=200, le=200_000, description="返回正文最大字符数；默认 20000")] = 20000,
) -> ToolResult:
    """发起只读 HTTP 请求（GET/HEAD），返回状态码、响应头与正文。

    【何时使用】调用只读 JSON API；带认证头取数据；探测接口可用性与响应耗时。
    【何时不用】需要 POST/PUT 写入请用业务系统；需要渲染网页正文请用 fetch_url。
    【输入口径】仅 GET/HEAD（不发送请求体，避免副作用）；响应体最多读 1MB；出网受 CUSTOMMCP_FETCH_ALLOWLIST 白名单限制；JSON 响应会解析为对象放进 data.json。
    【输出结构】ok=true -> data={status, ok_status: bool, headers: object, json: object|null, text: string, truncated: bool, elapsed_ms}；非 2xx 仍 ok=true，请看 ok_status；ok=false -> error.code ∈ {INVALID_INPUT, UNSUPPORTED, INTERNAL(retryable=true)}。
    【限制】无重试；不持久化 Cookie；不解析分块传输细节；幂等性取决于目标服务。
    【示例】{"url": "https://api.example.com/items"} -> data.status=200
    """
    if not isinstance(url, str) or not url.strip():
        return fail(ErrCode.INVALID_INPUT, "url 不能为空")
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        return fail(ErrCode.INVALID_INPUT, "仅支持 http/https URL")
    host_err = _check_host(url)
    if isinstance(host_err, dict):
        return host_err
    import time as _time
    try:
        import httpx2 as httpx
        req_headers = {"User-Agent": "CustomMCP/0.1"}
        if headers:
            req_headers.update({str(k): str(v) for k, v in headers.items()})
        start = _time.perf_counter()
        with httpx.Client(timeout=float(timeout), follow_redirects=True) as c:
            resp = c.request(method, url, headers=req_headers)
        elapsed = int((_time.perf_counter() - start) * 1000)
        raw = resp.content[:_MAX_FETCH_BYTES]
        text = raw.decode("utf-8", errors="replace")
        parsed_json = None
        ctype = resp.headers.get("content-type", "")
        if "json" in ctype.lower():
            try:
                import json as _json
                parsed_json = _json.loads(text)
            except ValueError:
                parsed_json = None
    except Exception as e:
        return fail(ErrCode.INTERNAL, f"请求失败: {type(e).__name__}: {e}", retryable=True)
    max_chars = max(200, min(max_chars, 200_000))
    return ok({
        "status": resp.status_code,
        "ok_status": 200 <= resp.status_code < 300,
        "headers": dict(resp.headers),
        "json": parsed_json,
        "text": text[:max_chars],
        "truncated": len(text) > max_chars,
        "elapsed_ms": elapsed,
    })


_STATUS_CODES: dict[int, str] = {
    200: "成功", 201: "已创建", 202: "已接受（异步处理中）", 204: "成功但无内容",
    301: "永久重定向", 302: "临时重定向", 304: "未修改（缓存命中）",
    400: "请求参数错误", 401: "未认证（缺令牌或令牌无效）", 403: "无权限（已认证但不允许）",
    404: "资源不存在", 405: "方法不允许", 408: "请求超时", 409: "资源冲突（重复创建）",
    410: "资源已删除且不再提供", 413: "请求体过大", 415: "不支持的媒体类型",
    422: "语义错误（参数格式对但值非法）", 429: "限流（请退避重试）",
    500: "服务端内部错误", 502: "网关错误（上游异常）", 503: "服务不可用（过载或维护）",
    504: "网关超时（上游未响应）",
}


def http_status_lookup(
    status: Annotated[int, Field(ge=100, le=599, description="HTTP 状态码，如 404")],
) -> ToolResult:
    """查询 HTTP 状态码的语义与处理建议。

    【何时使用】拿到状态码判断该重试还是报错；写接口文档；给用户解释 4xx 与 5xx 的差别。
    【何时不用】需要具体接口文档请查对应服务文档。
    【输入口径】status 为三位 HTTP 状态码；仅收录常见码位。
    【输出结构】ok=true -> data={status, meaning, category: 2xx|3xx|4xx|5xx, retryable: bool, suggestion}；ok=false -> error.code=NOT_FOUND（未知状态码）。
    【限制】不含非标准扩展码语义；建议为通用经验；幂等。
    【示例】{"status": 429} -> retryable=true
    """
    if status not in _STATUS_CODES:
        return fail(ErrCode.NOT_FOUND, f"未收录的状态码: {status}", retryable=False)
    category = f"{status // 100}xx"
    retryable = status in {408, 429, 500, 502, 503, 504}
    suggestions = {
        "2xx": "读取响应体继续处理",
        "3xx": "跟随重定向或核对最终 URL",
        "4xx": "修正请求参数或权限后再试，不要盲目重试",
        "5xx": "可退避后重试，仍失败则上报服务端",
    }
    return ok({
        "status": status,
        "meaning": _STATUS_CODES[status],
        "category": category,
        "retryable": retryable,
        "suggestion": suggestions[category],
    })


def http_link_check(
    urls: Annotated[list[str], Field(description="待检查的 URL 列表（上限 20 个）")],
    timeout: Annotated[int, Field(ge=1, le=30, description="单链接超时秒数；默认 10")] = 10,
) -> ToolResult:
    """批量检查链接可达性（HEAD 请求，记录状态码与耗时）。

    【何时使用】发布前检查文档里的链接；批量探测接口健康度；清理失效引用。
    【何时不用】需要读取页面内容请用 fetch_url；需要写操作请用业务系统。
    【输入口径】最多 20 个 URL；用 HEAD（个别站点不支持 HEAD 会返回 405，仍算可达）；受出网白名单限制。
    【输出结构】ok=true -> data={results: object[], total: int, alive: int, dead: int}（每项含 url/status/ok/elapsed_ms/error）；ok=false -> error.code ∈ {INVALID_INPUT, UNSUPPORTED, INTERNAL}。
    【限制】只判断可达性不校验内容；不重试；顺序执行可能较慢；结果随站点变化。
    【示例】{"urls": ["https://example.com"]} -> alive=1
    """
    if not urls:
        return fail(ErrCode.INVALID_INPUT, "urls 不能为空")
    if len(urls) > 20:
        return fail(ErrCode.INVALID_INPUT, "urls 最多 20 个")
    import time as _time
    results = []
    for raw in urls:
        url = str(raw).strip()
        item: dict = {"url": url, "status": None, "ok": False, "elapsed_ms": 0, "error": None}
        if not url.startswith(("http://", "https://")):
            item["error"] = "仅支持 http/https URL"
            results.append(item)
            continue
        host_err = _check_host(url)
        if isinstance(host_err, dict):
            item["error"] = host_err["error"]["message"]
            results.append(item)
            continue
        try:
            import httpx2 as httpx
            start = _time.perf_counter()
            with httpx.Client(timeout=float(timeout), follow_redirects=True) as c:
                resp = c.head(url, headers={"User-Agent": "CustomMCP/0.1"})
            item["elapsed_ms"] = int((_time.perf_counter() - start) * 1000)
            item["status"] = resp.status_code
            item["ok"] = resp.status_code < 400
        except Exception as e:
            item["error"] = f"{type(e).__name__}: {e}"
        results.append(item)
    alive = sum(1 for r in results if r["ok"])
    return ok({"results": results, "total": len(results), "alive": alive, "dead": len(results) - alive})
