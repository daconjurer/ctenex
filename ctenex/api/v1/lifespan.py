from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

from ctenex.core.db.async_session import db_connection


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator:
    yield
    await db_connection.close_engine()
