import asyncio
from time import perf_counter
from typing import Awaitable, Callable
from uuid import UUID

from loguru import logger

from ctenex.domain.contracts import ContractCode
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.result import AddOrderResult
from ctenex.domain.order_book.order.model import Order

Persist = Callable[[AddOrderResult], Awaitable[None]]
PersistCancel = Callable[[Order], Awaitable[None]]


class ContractHaltedError(Exception):
    """A persist failed after the book changed, so memory and Postgres disagree."""

    def __init__(self, contract: ContractCode):
        super().__init__(f"contract {contract.value} is halted until it is rebuilt")
        self.contract = contract


class Dispatcher:
    """The entry point for writes to the engine: one match cycle at a time per contract.

    The engine is synchronous and not thread-safe, so every write goes through here,
    on the event loop. A cycle is the match plus `persist`, held under the contract's
    lock so the next order never matches against a book that is not yet persisted.
    Contracts do not block each other.

    Failure policy: the engine has already changed the book when `persist` runs, and
    it cannot undo that. If `persist` fails, the contract is halted: its writes are
    refused, so no order ever matches against a book Postgres does not have. Rebuilding
    the book from Postgres (a restart) is the recovery.
    """

    def __init__(
        self,
        engine: MatchingEngine,
        persist: Persist | None = None,
        persist_cancel: PersistCancel | None = None,
    ):
        self.engine = engine
        self.persist = persist
        self.persist_cancel = persist_cancel
        self._locks = {contract: asyncio.Lock() for contract in ContractCode}
        self._halted: set[ContractCode] = set()

    async def submit(self, order: Order) -> AddOrderResult:
        queued = perf_counter()
        async with self._locks[order.contract_id]:
            started = perf_counter()
            self._refuse_if_halted(order.contract_id)
            result = self.engine.add_order(order)
            if self.persist:
                await self._persisted(order.contract_id, self.persist(result))
            self._log_cycle(order.contract_id, queued, started)
            return result

    async def cancel(self, order_id: UUID) -> Order | None:
        order = self.engine.get_order(order_id)
        if order is None:
            return None
        async with self._locks[order.contract_id]:
            self._refuse_if_halted(order.contract_id)
            cancelled = self.engine.cancel_order(order_id)
            if cancelled and self.persist_cancel:
                await self._persisted(order.contract_id, self.persist_cancel(cancelled))
            return cancelled

    @staticmethod
    def _log_cycle(contract: ContractCode, queued: float, started: float) -> None:
        # The evidence for the lock-versus-queue choice: if lock waits grow, move to a queue
        logger.info(
            f"{contract.value} cycle: lock wait {(started - queued) * 1000:.1f} ms, "
            f"match and persist {(perf_counter() - started) * 1000:.1f} ms"
        )

    def _refuse_if_halted(self, contract: ContractCode) -> None:
        if contract in self._halted:
            raise ContractHaltedError(contract)

    async def _persisted(self, contract: ContractCode, persisting: Awaitable[None]):
        try:
            await persisting
        except BaseException:
            # Includes cancellation: a persist cut short leaves the same disagreement
            self._halted.add(contract)
            logger.critical(f"Persist failed for {contract.value}: contract halted")
            raise
