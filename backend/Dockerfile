# Wo backend production image (native linux/arm64 on Apple Silicon & linux/amd64)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1

WORKDIR /app

# tzdata is required for ZoneInfo("Asia/Shanghai") in reminder and accounting loops.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir -i https://mirrors.cloud.tencent.com/pypi/simple/ uv

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

RUN mkdir -p /var/lib/wo/storage

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"

# IMPORTANT: keep --workers 1. Lifespan background loops run in every worker,
# so >1 worker would trigger duplicate reminders / double auto-accounting.
# Behind a reverse proxy over Tailscale, container sees Docker bridge gateway IP, so
# FORWARDED_ALLOW_IPS defaults to '*' (ensure port 8000 is not exposed publicly).
CMD ["sh", "-c", "exec /app/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips=${FORWARDED_ALLOW_IPS:-*}"]
