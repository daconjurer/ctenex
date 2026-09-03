"""Pytest bootstrap.

Loads `.env.test` into the process environment before any `ctenex` module is
imported, so the DB-backed test suite talks to the throwaway Postgres from
`docker-compose.test.yaml` instead of a developer's `.env` database.

Environment variables already set by the caller win, so CI can override the
connection string without editing the file.
"""

from pathlib import Path

_ENV_TEST = Path(__file__).parent / ".env.test"


def _load_env_test() -> None:
    import os

    if not _ENV_TEST.is_file():
        return

    for raw_line in _ENV_TEST.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


_load_env_test()
