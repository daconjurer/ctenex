# syntax = docker/dockerfile:1.2

# Build argument for Python version
ARG PYTHON_VERSION=3.12

# Platform args for multi-arch builds
ARG TARGETARCH
ARG TARGETPLATFORM=linux/amd64

FROM --platform=$TARGETPLATFORM python:${PYTHON_VERSION}-slim as python-base

# Builder stage
FROM python-base as builder

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

ENV UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_LINK_MODE=copy

COPY pyproject.toml uv.lock ./
COPY ctenex ./ctenex
COPY README.md ./
# Matches the previous `poetry install --without dev`: every dependency
# group except dev (dev tooling has no place in the runtime image).
RUN uv sync --frozen --all-groups --no-group dev

ENV PATH="/app/.venv/bin:$PATH"

# Runs the migrations and seeds the reference data (the compose `migrate` service)
FROM builder as migrations

COPY alembic.ini ./
COPY alembic ./alembic

CMD ["python3", "-m", "ctenex.init_db"]

# Last stage, so it is what a plain `docker build` produces
FROM builder as app

CMD ["python3", "-m", "ctenex.api.main"]
