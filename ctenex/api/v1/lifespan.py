from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

from ctenex.core.db.async_session import db_connection


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator:
    # Contracts by id, filled on first use (see `validated_order`)
    app.state.contracts = {}
    yield
    await db_connection.close_engine()
