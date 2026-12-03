# syntax = docker/dockerfile:1.2

# Builds for the host's platform (or `--platform`), so arm64 hosts run natively.
# Pinned by digest, which Dependabot refreshes; it cannot read an image through a
# build argument, so the version is written out.
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b as python-base

FROM ghcr.io/astral-sh/uv:0.13.12 as uv

# Builder stage
FROM python-base as builder

COPY --from=uv /uv /uvx /bin/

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
