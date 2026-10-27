from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

from ctenex.domain.engine.dispatcher import Dispatcher
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.persistence.seed import build_contracts


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator:
    # Instantiate the matching engine
    app.state.matching_engine = MatchingEngine()
    app.state.matching_engine.start()
    # Writes go through the dispatcher; reads use the engine directly (on the event loop)
    app.state.dispatcher = Dispatcher(app.state.matching_engine)
    app.state.contracts = {c.contract_id: c for c in build_contracts()}
    yield
    # Clean up all order books
    app.state.matching_engine.stop()
