# syntax=docker/dockerfile:1
# Multi-stage: build the dashboard, install Python deps with uv, run as non-root.
# Default command serves the offline demo (fixtures + FakeLLM) on $PORT (7860 for HF Spaces).

FROM node:22-slim AS dashboard
WORKDIR /dashboard
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY dashboard/ ./
RUN npm run build

FROM python:3.11-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    STOCK_AGENT_PROFILE=demo \
    DATA_DIR=/app/data \
    PORT=7860
COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /usr/local/bin/uv
RUN useradd --create-home --uid 1000 app
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src/ src/
COPY config/ config/
COPY evals/ evals/
COPY docs/ docs/
COPY tests/fixtures/ tests/fixtures/
RUN uv sync --frozen --no-dev && mkdir -p /app/data /app/reports && chown -R app:app /app
COPY --from=dashboard /dashboard/dist dashboard/dist
USER app
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/v1/health')"
CMD ["sh", "-c", ".venv/bin/uvicorn stock_agent.api.app:create_app --factory --host 0.0.0.0 --port ${PORT}"]
