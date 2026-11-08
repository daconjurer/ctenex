import sys
from typing import Literal

from loguru import logger

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


def configure_logging(level: LogLevel) -> None:
    """Replace loguru's default handler, which logs everything from DEBUG up."""
    logger.remove()
    logger.add(sys.stderr, level=level)
