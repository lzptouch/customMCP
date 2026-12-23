"""简单共享令牌鉴权（无多租户）。

模式：一个连接地址 + 一枚（或多枚）访问令牌。持有令牌即可使用全部工具与提示词，
不区分使用者身份、不做工具面过滤与配额。令牌只出现在环境变量 / 启动参数中，不进代码库。

服务端（MCPServer）在启用鉴权时自动装配 BearerAuthBackend + RequireAuthMiddleware：
未携带或携带错误 Bearer Token 的请求返回 401。
"""

from __future__ import annotations

import secrets

from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings

SCOPE = "mcp"


def generate_token() -> str:
    return secrets.token_urlsafe(32)


class StaticTokenVerifier(TokenVerifier):
    """静态令牌校验：token ∈ 配置集合即放行，所有令牌等价（共享身份）。"""

    def __init__(self, tokens: set[str]):
        if not tokens:
            raise ValueError("tokens 不能为空")
        self._tokens = tokens

    async def verify_token(self, token: str) -> AccessToken | None:
        if token not in self._tokens:
            return None
        return AccessToken(
            token=token,
            client_id="shared",
            scopes=[SCOPE],
            subject="shared-user",
        )


def build_auth(api_token: str | None, base_url: str) -> tuple[AuthSettings | None, StaticTokenVerifier | None]:
    """按启动参数构造鉴权配置；api_token 为 None 则不启用鉴权（仅本地调试用）。"""
    if not api_token:
        return None, None
    settings = AuthSettings(
        issuer_url=base_url,
        resource_server_url=base_url,
        required_scopes=[SCOPE],
        validate_token_resource=False,
    )
    tokens = {t.strip() for t in api_token.split(",") if t.strip()}
    return settings, StaticTokenVerifier(tokens)
