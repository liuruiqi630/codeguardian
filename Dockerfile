FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# 先只拷贝依赖清单，最大化层缓存命中
COPY requirements.txt ./

# 默认官方源；网络受限时通过 .env 的 PIP_INDEX_URL 指向镜像源
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN pip install --no-cache-dir --timeout 120 --retries 10 \
    -i "${PIP_INDEX_URL}" \
    -r requirements.txt

# 以非 root 运行
RUN useradd --create-home --uid 10001 appuser

COPY --chown=appuser:appuser main.py agents.py mcp_server.py jobs.py ./

USER appuser

EXPOSE 8000

# 默认启动主服务；mcp-server 在 compose 中通过 command 覆写为 8001
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
