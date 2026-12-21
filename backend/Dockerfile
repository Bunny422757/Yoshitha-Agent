FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /bin/uv
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=secret,id=dependency_ca \
    if [ -f /run/secrets/dependency_ca ]; then \
        cat /etc/ssl/certs/ca-certificates.crt /run/secrets/dependency_ca > /tmp/build-ca.pem; \
        export SSL_CERT_FILE=/tmp/build-ca.pem; \
    fi; \
    uv sync --locked --no-dev --no-install-project && rm -f /tmp/build-ca.pem
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
RUN useradd --system --no-create-home appuser
USER appuser
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers", "--ws", "websockets", "--ws-max-size", "4096", "--ws-max-queue", "16", "--ws-per-message-deflate", "false"]
