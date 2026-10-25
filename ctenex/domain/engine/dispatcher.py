import asyncio
from typing import Awaitable, Callable
from uuid import UUID

from ctenex.domain.contracts import ContractCode
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.result import AddOrderResult
from ctenex.domain.order_book.order.model import Order

Persist = Callable[[AddOrderResult], Awaitable[None]]


class Dispatcher:
    """The entry point for writes to the engine: one match cycle at a time per contract.

    The engine is synchronous and not thread-safe, so every write goes through here,
    on the event loop. A cycle is the match plus `persist`, held under the contract's
    lock so the next order never matches against a book that is not yet persisted.
    Contracts do not block each other.
    """

    def __init__(self, engine: MatchingEngine, persist: Persist | None = None):
        self.engine = engine
        self.persist = persist
        self._locks = {contract: asyncio.Lock() for contract in ContractCode}

    async def submit(self, order: Order) -> AddOrderResult:
        async with self._locks[order.contract_id]:
            result = self.engine.add_order(order)
            if self.persist:
                await self.persist(result)
            return result

    async def cancel(self, order_id: UUID) -> Order | None:
        order = self.engine.get_order(order_id)
        if order is None:
            return None
        async with self._locks[order.contract_id]:
            return self.engine.cancel_order(order_id)
