# CustomMCP 通用 MCP 服务器镜像
# 构建：docker build -t custommcp:0.1.0 .
# 运行：docker run -d -p 8607:8607 -e CUSTOMMCP_API_TOKEN=<token> custommcp:0.1.0

########## 构建阶段：用 uv 安装依赖 + 项目 ##########
FROM python:3.13-slim AS builder
RUN pip install --no-cache-dir uv
WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# 先拷依赖描述，最大化层缓存
COPY pyproject.toml uv.lock ./
COPY src ./src

RUN uv sync --locked --no-dev --no-install-project \
    && uv sync --locked --no-dev

########## 运行阶段：精简镜像 + 非 root 用户 ##########
FROM python:3.13-slim

COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/src /app/src

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CUSTOMMCP_FS_ROOT=/srv/custommcp-fs

RUN useradd --system --uid 10001 --create-home custommcp \
    && mkdir -p /srv/custommcp-fs \
    && chown -R custommcp:custommcp /srv/custommcp-fs

USER custommcp
EXPOSE 8607

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import socket;s=socket.create_connection(('127.0.0.1',8607),4);s.close()" || exit 1

CMD ["python", "-m", "custommcp.server", "--transport", "streamable-http", \
     "--host", "0.0.0.0", "--port", "8607"]
