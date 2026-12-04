FROM python:3.12-alpine3.24@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89 AS python-dependencies

WORKDIR /build

COPY requirements.txt .

RUN apk upgrade --no-cache \
    && apk add --no-cache build-base cargo \
    && CARGO_HOME=/tmp/opsforge-cargo pip wheel --no-cache-dir \
      --wheel-dir /wheels -r requirements.txt \
    && rm -rf /tmp/opsforge-cargo

FROM python:3.12-alpine3.24@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
COPY --from=python-dependencies /wheels /wheels

RUN apk upgrade --no-cache \
    && apk add --no-cache ca-certificates libffi libgcc libstdc++ \
    && pip install --no-cache-dir --no-index --find-links=/wheels -r requirements.txt \
    && python -m pip check \
    && python -c "import bcrypt, cryptography, greenlet, httptools, psycopg2, pydantic_core, uvloop, watchfiles, websockets, yaml" \
    && rm -rf /wheels

RUN addgroup -S -g 10001 opsforge \
    && adduser -S -D -H -u 10001 -G opsforge opsforge

COPY --chown=opsforge:opsforge . .

USER 10001:10001

EXPOSE 8000

STOPSIGNAL SIGTERM

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health/ready', timeout=3).read()"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "30"]
