from functools import lru_cache

from pydantic import Field

from ctenex.core.logs import LogLevel
from ctenex.settings.api import APISettings
from ctenex.settings.base import CommonSettings
from ctenex.settings.postgres import PostgresSettings


class AppSettings(CommonSettings):
    api: APISettings = APISettings()
    db: PostgresSettings = PostgresSettings()

    environment: str = Field(validation_alias="ENVIRONMENT", default="dev")
    # DEBUG logs every order and trade, which costs more than matching them
    log_level: LogLevel = Field(
        validation_alias="LOG_LEVEL",
        default="INFO",
    )

    project_name: str = "CTENEX (Commodity Trading Exchange)"
    project_description: str = "A FastAPI-based API for commodity trading exchange."


@lru_cache(maxsize=1)
def get_app_settings() -> AppSettings:
    return AppSettings()
