import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from time import perf_counter
from uuid import UUID, uuid4

from loguru import logger

from ctenex.domain.commands import CancelOrder, PlaceOrder
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import ContractId, Order
from ctenex.domain.outcomes import (
    CancelOrderOutcome,
    OrderNotLive,
    PlaceOrderOutcome,
    Result,
)

Persist = Callable[[PlaceOrderOutcome], Awaitable[None]]
PersistCancel = Callable[[CancelOrderOutcome], Awaitable[None]]
Clock = Callable[[], datetime]
OrderIds = Callable[[], UUID]
Owned = Callable[[ContractId], bool]

TICK = timedelta(microseconds=1)  # Postgres timestamps resolve to the microsecond


def utc_now() -> datetime:
    return datetime.now(UTC)


class ContractHaltedError(Exception):
    """A persist failed after the book changed, so memory and Postgres disagree."""

    def __init__(self, contract: ContractId):
        super().__init__(f"contract {contract} is halted until it is rebuilt")


class Dispatcher:
    """The entry point for writes to the engine: one match cycle at a time per contract.

    The engine is synchronous and not thread-safe, so every write goes through here,
    on the event loop. A cycle is the match plus `persist`, held under the contract's
    lock so the next order never matches against a book that is not yet persisted.
    Contracts do not block each other.

    Failure policy: the engine has already changed the book when `persist` runs, and
    it cannot undo that. If `persist` fails, the contract is halted: its writes are
    refused, so no order ever matches against a book Postgres does not have. Rebuilding
    the book from Postgres (a restart) is the recovery. A contract is refused the same
    way once `owned` turns false for it: another process may be writing it.

    Time priority: each cycle stamps its order's `placed_at` under the lock, strictly
    increasing per contract, so `placed_at` order is the book's queue order whatever
    the wall clock does. Recovery replays the book in that order.

    A command carries neither time nor id: the dispatcher reads both from its sources,
    `clock` and `order_ids`, when the order is born.
    """

    def __init__(
        self,
        engine: MatchingEngine,
        persist: Persist | None = None,
        persist_cancel: PersistCancel | None = None,
        clock: Clock = utc_now,
        owned: Owned = lambda _: True,
        order_ids: OrderIds = uuid4,
    ):
        self.engine = engine
        self.persist = persist
        self.persist_cancel = persist_cancel
        self._clock = clock
        self._order_ids = order_ids
        self._owned = owned
        self._last_placed: dict[ContractId, datetime] = {}
        # One lock per book: the engine was started with the registry's contracts
        self._locks = {contract: asyncio.Lock() for contract in engine.order_books}
        self._halted: set[ContractId] = set()

    async def submit(self, command: PlaceOrder) -> PlaceOrderOutcome:
        queued = perf_counter()
        contract = command.contract_id
        async with self._locks[contract]:
            started = perf_counter()
            self._refuse_if_halted(contract)
            # The order is born here, stamped in its contract's sequence; VS-570 moves
            # its building into the engine, and VS-587 hands the engine its id and time
            order = Order(
                id=self._order_ids(),
                **asdict(command),
                placed_at=self._next_placed_at(contract),
            )
            result = self.engine.add_order(order)
            if self.persist:
                await self._persisted(contract, self.persist(result))
            # pragma: no mutate start
            self._log_cycle(contract, queued, started)  # only logs
            # pragma: no mutate end
            return result

    async def cancel(
        self,
        command: CancelOrder,
    ) -> Result[CancelOrderOutcome, OrderNotLive]:
        order = self.engine.get_order(command.order_id)
        if order is None:
            return OrderNotLive(order_id=command.order_id)
        async with self._locks[order.contract_id]:
            self._refuse_if_halted(order.contract_id)
            # Decided under the lock: the order may have filled while this waited
            outcome = self.engine.cancel_order(command)
            if isinstance(outcome, CancelOrderOutcome) and self.persist_cancel:
                await self._persisted(order.contract_id, self.persist_cancel(outcome))
            return outcome

    def continue_after(self, contract: ContractId, placed_at: datetime) -> None:
        """Stamp the contract's next order after `placed_at`, one already in its book."""
        last = self._last_placed.get(contract, placed_at)
        self._last_placed[contract] = max(last, placed_at)

    def _next_placed_at(self, contract: ContractId) -> datetime:
        now = self._clock()
        last = self._last_placed.get(contract)
        placed = now if last is None else max(now, last + TICK)
        self._last_placed[contract] = placed
        return placed

    @staticmethod
    def _log_cycle(contract: ContractId, queued: float, started: float) -> None:
        # The evidence for the lock-versus-queue choice: if lock waits grow, move to a queue
        logger.info(
            "{} cycle: lock wait {:.1f} ms, match and persist {:.1f} ms",
            contract,
            (started - queued) * 1000,
            (perf_counter() - started) * 1000,
        )

    def _refuse_if_halted(self, contract: ContractId) -> None:
        # A loss during the cycle is caught by the write itself, which then fails:
        # it runs on the session holding the contract's ownership lock
        if contract in self._halted or not self._owned(contract):
            raise ContractHaltedError(contract)

    async def _persisted(self, contract: ContractId, persisting: Awaitable[None]):
        try:
            await persisting
        except BaseException:
            # Includes cancellation: a persist cut short leaves the same disagreement
            self._halted.add(contract)
            logger.critical("Persist failed for {}: contract halted", contract)
            raise
