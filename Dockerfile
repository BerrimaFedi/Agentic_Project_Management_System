# syntax=docker/dockerfile:1
FROM ghcr.io/github/github-mcp-server:v2.4.2 AS mcp

FROM python:3.13-slim AS base
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    FASTEMBED_CACHE_PATH=/models HF_HUB_DISABLE_TELEMETRY=1
COPY --from=mcp /server/github-mcp-server /usr/local/bin/github-mcp-server
COPY requirements.lock requirements-dev.lock ./

FROM base AS dev
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements-dev.lock
COPY . .

FROM base AS prod
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.lock
COPY app ./app
COPY kb ./kb
RUN useradd --create-home app && mkdir -p /models && chown app /models
USER app
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
