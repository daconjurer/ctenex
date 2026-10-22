import pytest
from pydantic import PostgresDsn

from ctenex.settings.postgres import PostgresSettings

URI = "postgresql+asyncpg://u:p@h:5432/d"


def test_uri_from_parts(monkeypatch: pytest.MonkeyPatch):
    for key, value in {
        "DB_USER": "u",
        "DB_PASS": "p",
        "DB_HOST": "h",
        "DB_NAME": "d",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("DB_URI", raising=False)

    assert str(PostgresSettings(_env_file=None).uri) == URI


def test_uri_from_env_string(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DB_URI", URI)

    assert str(PostgresSettings(_env_file=None).uri) == URI


def test_uri_from_postgres_dsn():
    settings = PostgresSettings(DB_URI=PostgresDsn(URI), _env_file=None)

    assert str(settings.uri) == URI
