import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from time import perf_counter

from loguru import logger

from ctenex.domain.commands import CancelOrder, Cycle, JournaledCommand, PlaceOrder
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import ContractId, LastCycle
from ctenex.domain.outcomes import (
    CancelOrderOutcome,
    OrderNotLive,
    PlaceOrderOutcome,
    Result,
)

# Journal a cycle: its command, as numbered and timed, with the outcome it had
Persist = Callable[[Cycle[PlaceOrder], PlaceOrderOutcome], Awaitable[None]]
PersistCancel = Callable[[Cycle[CancelOrder], CancelOrderOutcome], Awaitable[None]]
Clock = Callable[[], datetime]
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
    `persist` journals the command with its outcome, so the journal holds exactly the
    commands the engine carried out, in order. Contracts do not block each other.

    Failure policy: the engine has already changed the book when `persist` runs, and
    it cannot undo that. If `persist` fails, the contract is halted: its writes are
    refused, so no order ever matches against a book Postgres does not have. Rebuilding
    the book from Postgres (a restart) is the recovery. A contract is refused the same
    way once `owned` turns false for it: another process may be writing it.

    Time priority: each cycle takes its time under the lock, strictly increasing per
    contract, and a place cycle's time is its order's `placed_at`, so `placed_at` order
    is the book's queue order whatever the wall clock does. Recovery loads the book in
    that order.

    Sequence: each cycle that changes the book takes its contract's next number under
    the lock, from 1 and with no gaps, a logical clock per contract. A place cycle's
    number is its order's id, so order ids skip the numbers cancels take. A command
    carries neither time nor id: the dispatcher gives the engine both.
    """

    def __init__(
        self,
        engine: MatchingEngine,
        persist: Persist,
        persist_cancel: PersistCancel,
        clock: Clock = utc_now,
        owned: Owned = lambda _: True,
    ):
        self.engine = engine
        self.persist = persist
        self.persist_cancel = persist_cancel
        self._clock = clock
        self._owned = owned
        self._last_time: dict[ContractId, datetime] = {}
        self._last_sequence: dict[ContractId, int] = {}
        # One lock per book: the engine was started with the registry's contracts
        self._locks = {contract: asyncio.Lock() for contract in engine.order_books}
        self._halted: set[ContractId] = set()

    async def submit(self, command: PlaceOrder) -> PlaceOrderOutcome:
        queued = perf_counter()
        contract = command.contract_id
        async with self._locks[contract]:
            started = perf_counter()
            self._refuse_if_halted(contract)
            cycle = self._next_cycle(command)
            result = self.engine.place_order(
                command,
                sequence=cycle.sequence,
                placed_at=cycle.at,
            )
            await self._persisted(contract, self.persist(cycle, result))
            # pragma: no mutate start
            self._log_cycle(contract, queued, started)  # only logs
            # pragma: no mutate end
            return result

    async def cancel(
        self,
        command: CancelOrder,
    ) -> Result[CancelOrderOutcome, OrderNotLive]:
        contract = command.contract_id
        if contract not in self._locks:
            return OrderNotLive(contract_id=contract, order_id=command.order_id)
        async with self._locks[contract]:
            self._refuse_if_halted(contract)
            # Decided under the lock: the order may have filled while this waited
            outcome = self.engine.cancel_order(command)
            if isinstance(outcome, CancelOrderOutcome):
                # A rejection changed nothing, so it takes no number and is not journaled
                cycle = self._next_cycle(command)
                await self._persisted(contract, self.persist_cancel(cycle, outcome))
            return outcome

    def continue_after(self, contract: ContractId, last: LastCycle) -> None:
        """Number and time the contract's next cycle after `last`, its journal's end.

        The journal wins over memory: a cycle that failed to be journaled gave nobody
        its number, so the number is free again.
        """
        self._last_sequence[contract] = last.sequence
        self._last_time[contract] = last.at

    def _next_cycle[C: JournaledCommand](self, command: C) -> Cycle[C]:
        contract = command.contract_id
        return Cycle(
            command=command,
            sequence=self._next_sequence(contract),
            at=self._next_time(contract),
            engine_version=self.engine.VERSION,
        )

    def _next_sequence(self, contract: ContractId) -> int:
        sequence = self._last_sequence.get(contract, 0) + 1
        self._last_sequence[contract] = sequence
        return sequence

    def _next_time(self, contract: ContractId) -> datetime:
        now = self._clock()
        last = self._last_time.get(contract)
        time = now if last is None else max(now, last + TICK)
        self._last_time[contract] = time
        return time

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
