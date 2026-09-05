"""Pytest bootstrap.

Sets the test-only DB connection before any `ctenex` module is imported, so
the DB-backed test suite talks to the throwaway Postgres from
`docker-compose.test.yaml` instead of a developer's own `.env` database.

Environment variables already set by the caller win (`os.environ.setdefault`),
so CI can override the connection without touching this file.
"""

import os

from pydantic import BaseModel


class TestDbEnv(BaseModel):
    DB_USER: str = "ctenex"
    DB_PASS: str = "ctenex"
    DB_NAME: str = "ctenex_test"
    DB_HOST: str = "localhost"
    DB_URI: str = "postgresql+asyncpg://ctenex:ctenex@localhost:5433/ctenex_test"
    ENVIRONMENT: str = "test"


for _key, _value in TestDbEnv().model_dump().items():
    os.environ.setdefault(_key, _value)
