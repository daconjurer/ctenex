import asyncio
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from uuid import uuid4

import pytest

from ctenex.domain.commands import CancelOrder, Cycle, JournaledCommand
from ctenex.domain.engine.dispatcher import (
    Clock,
    ContractHaltedError,
    Dispatcher,
    utc_now,
)
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import ContractId, LastCycle
from ctenex.domain.enums import OrderSide, ProcessedOrderStatus
from ctenex.domain.outcomes import CancelOrderOutcome, OrderNotLive, PlaceOrderOutcome
from ctenex.seed import DE_BL_MAR_25, SEEDED_CONTRACTS, UK_BL_MAR_25
from tests.fixtures.domain import discard, place_limit


def _dispatcher(
    persist=discard,
    persist_cancel=discard,
    clock: Clock = utc_now,
) -> Dispatcher:
    engine = MatchingEngine()
    engine.start(SEEDED_CONTRACTS)
    return Dispatcher(engine, persist, persist_cancel, clock)


NOW = datetime(2025, 1, 1, tzinfo=UTC)


class TestDispatcher:
    async def test_cycles_on_one_contract_run_one_at_a_time_in_submission_order(self):
        # Setup
        active, peak, persisted = 0, 0, []

        async def slow_persist(_: object, placed_order_outcome: PlaceOrderOutcome):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            persisted.append(placed_order_outcome.order.id)
            active -= 1

        dispatcher = _dispatcher(slow_persist)
        commands = [place_limit(uuid4(), OrderSide.BUY, "100") for _ in range(5)]

        # Test
        placed_order_outcomes = await asyncio.gather(
            *(dispatcher.submit(c) for c in commands),
        )

        # Validation
        assert peak == 1
        assert persisted == [
            placed_order_outcome.order.id
            for placed_order_outcome in placed_order_outcomes
        ]

    async def test_a_slow_cycle_on_one_contract_does_not_block_another(self):
        # Setup: persisting a UK order waits for the gate, persisting a DE order does not
        gate = asyncio.Event()

        async def persist(_: object, placed_order_outcome: PlaceOrderOutcome):
            if placed_order_outcome.order.contract_id == UK_BL_MAR_25:
                await gate.wait()

        dispatcher = _dispatcher(persist)
        uk = place_limit(
            uuid4(),
            OrderSide.BUY,
            "100",
            contract=UK_BL_MAR_25,
        )
        de = place_limit(
            uuid4(),
            OrderSide.BUY,
            "100",
            contract=DE_BL_MAR_25,
        )
        blocked = asyncio.create_task(dispatcher.submit(uk))
        await asyncio.sleep(0)  # the UK cycle is now holding its lock

        # Test
        await asyncio.wait_for(dispatcher.submit(de), timeout=1)

        # Validation
        assert not blocked.done()
        gate.set()
        await blocked

    async def test_a_halted_contract_leaves_the_others_running(self):
        # Setup
        async def persist(_: object, placed_order_outcome: PlaceOrderOutcome):
            if placed_order_outcome.order.contract_id == UK_BL_MAR_25:
                raise RuntimeError("db down")

        dispatcher = _dispatcher(persist)
        with pytest.raises(RuntimeError):
            await dispatcher.submit(place_limit(uuid4(), OrderSide.BUY, "100"))

        # Test
        de = place_limit(
            uuid4(),
            OrderSide.BUY,
            "100",
            contract=DE_BL_MAR_25,
        )
        placed_order_outcome = await dispatcher.submit(de)

        # Validation
        assert placed_order_outcome.order.contract_id == DE_BL_MAR_25
        with pytest.raises(ContractHaltedError):
            await dispatcher.submit(place_limit(uuid4(), OrderSide.BUY, "100"))

    async def test_an_order_matches_the_book_as_persisted_by_the_previous_cycle(self):
        # Setup: two buys race for one resting sell while each cycle awaits its persist
        async def slow_persist(*_: object):
            await asyncio.sleep(0.01)

        dispatcher = _dispatcher(slow_persist)
        await dispatcher.submit(place_limit(uuid4(), OrderSide.SELL, "100", "10"))
        buys = [place_limit(uuid4(), OrderSide.BUY, "100", "10") for _ in range(2)]

        # Test
        placed_order_outcomes = await asyncio.gather(
            *(dispatcher.submit(b) for b in buys),
        )

        # Validation
        assert [
            len(placed_order_outcome.trades)
            for placed_order_outcome in placed_order_outcomes
        ] == [1, 0]

    async def test_cancel_removes_a_resting_order(self):
        # Setup
        dispatcher = _dispatcher()
        sell = (
            await dispatcher.submit(place_limit(uuid4(), OrderSide.SELL, "100"))
        ).order

        # Test
        cancel_order_result = await dispatcher.cancel(
            CancelOrder(contract_id=sell.contract_id, order_id=sell.id),
        )

        # Validation
        assert isinstance(cancel_order_result, CancelOrderOutcome)
        assert cancel_order_result.order.status == ProcessedOrderStatus.CANCELLED
        assert dispatcher.engine.get_order(sell.contract_id, sell.id) is None

    async def test_each_contract_numbers_its_cycles_and_cancels_take_a_number(self):
        # Setup
        dispatcher = _dispatcher()

        async def place(contract: ContractId) -> int:
            command = place_limit(uuid4(), OrderSide.BUY, "100", contract=contract)
            return (await dispatcher.submit(command)).order.id

        # Test
        uk_first = await place(UK_BL_MAR_25)
        de_first = await place(DE_BL_MAR_25)
        await dispatcher.cancel(
            CancelOrder(contract_id=UK_BL_MAR_25, order_id=uk_first),
        )
        refused = await dispatcher.cancel(
            CancelOrder(contract_id=UK_BL_MAR_25, order_id=uk_first),
        )
        uk_next = await place(UK_BL_MAR_25)

        # Validation: the cancel took 2, the refused one changed nothing
        assert isinstance(refused, OrderNotLive)
        assert (uk_first, de_first, uk_next) == (1, 1, 3)

    async def test_cancel_of_an_unknown_order_is_refused_as_not_live(self):
        order_id = 999_999_999
        assert await _dispatcher().cancel(
            CancelOrder(contract_id=UK_BL_MAR_25, order_id=order_id),
        ) == OrderNotLive(
            contract_id=UK_BL_MAR_25,
            order_id=order_id,
        )

    async def test_cancel_under_an_unknown_contract_is_refused_as_not_live(self):
        # Setup
        dispatcher = _dispatcher()
        sell = (
            await dispatcher.submit(place_limit(uuid4(), OrderSide.SELL, "100"))
        ).order
        unknown = ContractId("NO-SUCH")

        # Test
        refused = await dispatcher.cancel(
            CancelOrder(contract_id=unknown, order_id=sell.id),
        )

        # Validation
        assert refused == OrderNotLive(contract_id=unknown, order_id=sell.id)
        assert dispatcher.engine.get_order(UK_BL_MAR_25, sell.id) is sell

    async def test_a_failed_persist_halts_the_contract(self):
        # Setup
        async def failing_persist(*_: object):
            raise RuntimeError("db down")

        dispatcher = _dispatcher(failing_persist)

        # Test
        with pytest.raises(RuntimeError):
            await dispatcher.submit(place_limit(uuid4(), OrderSide.SELL, "100"))
        [sell] = dispatcher.engine.get_orders(UK_BL_MAR_25)  # matched, not stored

        # Validation: the book changed and Postgres did not, so nothing more is accepted
        with pytest.raises(ContractHaltedError, match=UK_BL_MAR_25):
            await dispatcher.submit(place_limit(uuid4(), OrderSide.BUY, "100"))
        with pytest.raises(ContractHaltedError):
            await dispatcher.cancel(
                CancelOrder(contract_id=sell.contract_id, order_id=sell.id),
            )

    async def test_a_contract_is_refused_once_its_ownership_is_lost(self):
        # Setup
        lost = set()
        engine = MatchingEngine()
        engine.start(SEEDED_CONTRACTS)
        dispatcher = Dispatcher(
            engine,
            discard,
            discard,
            owned=lambda contract: contract not in lost,
        )
        sell = (
            await dispatcher.submit(place_limit(uuid4(), OrderSide.SELL, "100"))
        ).order

        # Test
        lost.add(UK_BL_MAR_25)

        # Validation: another process may be writing it now; the others still serve
        with pytest.raises(ContractHaltedError):
            await dispatcher.cancel(
                CancelOrder(contract_id=sell.contract_id, order_id=sell.id),
            )
        await dispatcher.submit(
            place_limit(uuid4(), OrderSide.BUY, "100", contract=DE_BL_MAR_25),
        )

    async def test_cancel_is_persisted(self):
        # Setup
        persisted = []

        async def persist_cancel(_: object, cancel_order_result: CancelOrderOutcome):
            persisted.append(cancel_order_result.order.id)

        dispatcher = _dispatcher(persist_cancel=persist_cancel)
        sell = (
            await dispatcher.submit(place_limit(uuid4(), OrderSide.SELL, "100"))
        ).order

        # Test
        await dispatcher.cancel(
            CancelOrder(contract_id=sell.contract_id, order_id=sell.id),
        )

        # Validation
        assert persisted == [sell.id]

    async def test_a_failed_cancel_persist_halts_the_order_s_contract_only(self):
        # Setup
        async def failing_persist_cancel(*_: object):
            raise RuntimeError("db down")

        dispatcher = _dispatcher(persist_cancel=failing_persist_cancel)
        sell = (
            await dispatcher.submit(place_limit(uuid4(), OrderSide.SELL, "100"))
        ).order

        # Test
        with pytest.raises(RuntimeError):
            await dispatcher.cancel(
                CancelOrder(contract_id=sell.contract_id, order_id=sell.id),
            )

        # Validation
        with pytest.raises(ContractHaltedError):
            await dispatcher.submit(place_limit(uuid4(), OrderSide.BUY, "100"))
        await dispatcher.submit(
            place_limit(uuid4(), OrderSide.BUY, "100", contract=DE_BL_MAR_25),
        )

    async def test_placed_at_follows_the_order_cycles_run_in(self):
        # Setup
        dispatcher = _dispatcher()
        buy = place_limit(uuid4(), OrderSide.BUY, "100")

        # Test: a command carries no time, the dispatcher stamps it in its cycle
        first = (await dispatcher.submit(buy)).order
        second = (await dispatcher.submit(buy)).order

        # Validation: recovery replays by placed_at, so it must match the queue
        assert first.placed_at < second.placed_at
        queue = dispatcher.engine.get_orders(UK_BL_MAR_25)
        assert [o.id for o in queue] == [first.id, second.id]

    @pytest.mark.parametrize(
        "clock_readings",
        [[NOW, NOW, NOW], [NOW, NOW - timedelta(seconds=1), NOW]],
        ids=["clock-stalls", "clock-steps-back"],
    )
    async def test_placed_at_strictly_increases_whatever_the_clock_does(
        self,
        clock_readings,
    ):
        # Setup
        readings = iter(clock_readings)
        dispatcher = _dispatcher(clock=lambda: next(readings))
        buy = place_limit(uuid4(), OrderSide.BUY, "100")

        # Test
        placed_order_outcomes = [await dispatcher.submit(buy) for _ in clock_readings]

        # Validation
        stamps = [
            placed_order_outcome.order.placed_at
            for placed_order_outcome in placed_order_outcomes
        ]
        assert all(a < b for a, b in pairwise(stamps))
        assert stamps[0] == NOW

    async def test_placed_at_is_per_contract(self):
        # Setup: a DE cycle far in the future does not push UK stamps forward
        readings = iter([NOW + timedelta(days=1), NOW])
        dispatcher = _dispatcher(clock=lambda: next(readings))
        de = place_limit(
            uuid4(),
            OrderSide.BUY,
            "100",
            contract=DE_BL_MAR_25,
        )
        uk = place_limit(uuid4(), OrderSide.BUY, "100")

        # Test
        await dispatcher.submit(de)
        placed_order_outcome = await dispatcher.submit(uk)

        # Validation
        assert placed_order_outcome.order.placed_at == NOW

    async def test_a_cancel_takes_the_next_number_and_time_into_the_journal(self):
        # Setup: the clock stalls, so every cycle's time comes from the last one's
        journal: list[Cycle[JournaledCommand]] = []

        async def persist(cycle: Cycle[JournaledCommand], _: object) -> None:
            journal.append(cycle)

        dispatcher = _dispatcher(persist, persist, clock=lambda: NOW)
        buy = (
            await dispatcher.submit(place_limit(uuid4(), OrderSide.BUY, "100"))
        ).order
        cancel = CancelOrder(contract_id=buy.contract_id, order_id=buy.id)

        # Test
        await dispatcher.cancel(cancel)
        await dispatcher.cancel(cancel)  # refused: not journaled

        # Validation
        assert [(c.sequence, c.at) for c in journal] == [
            (buy.id, buy.placed_at),
            (buy.id + 1, buy.placed_at + timedelta(microseconds=1)),
        ]
        assert journal[1].command == cancel

    async def test_continuing_after_the_journal_s_end_numbers_and_times_after_it(
        self,
    ):
        # Setup
        dispatcher = _dispatcher(clock=lambda: NOW)

        # Test
        dispatcher.continue_after(
            UK_BL_MAR_25,
            LastCycle(41, NOW + timedelta(seconds=2)),
        )
        order = (
            await dispatcher.submit(place_limit(uuid4(), OrderSide.BUY, "100"))
        ).order

        # Validation
        assert order.id == 42
        assert order.placed_at > NOW + timedelta(seconds=2)
