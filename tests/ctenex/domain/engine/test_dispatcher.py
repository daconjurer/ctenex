import asyncio
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from uuid import uuid4

import pytest

from ctenex.domain.engine.dispatcher import (
    Clock,
    ContractHaltedError,
    Dispatcher,
    utc_now,
)
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.result import AddOrderResult
from ctenex.domain.enums import OrderSide, ProcessedOrderStatus
from ctenex.seed import DE_BL_MAR_25, SEEDED_CONTRACTS, UK_BL_MAR_25
from tests.fixtures.domain import limit_order


def _dispatcher(
    persist=None,
    persist_cancel=None,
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

        async def slow_persist(result: AddOrderResult):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            persisted.append(result.order.id)
            active -= 1

        dispatcher = _dispatcher(slow_persist)
        orders = [limit_order(uuid4(), OrderSide.BUY, "100") for _ in range(5)]

        # Test
        await asyncio.gather(*(dispatcher.submit(o) for o in orders))

        # Validation
        assert peak == 1
        assert persisted == [o.id for o in orders]

    async def test_a_slow_cycle_on_one_contract_does_not_block_another(self):
        # Setup: persisting a UK order waits for the gate, persisting a DE order does not
        gate = asyncio.Event()

        async def persist(result: AddOrderResult):
            if result.order.contract_id == UK_BL_MAR_25:
                await gate.wait()

        dispatcher = _dispatcher(persist)
        uk = limit_order(
            uuid4(),
            OrderSide.BUY,
            "100",
            contract=UK_BL_MAR_25,
        )
        de = limit_order(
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
        async def persist(result: AddOrderResult):
            if result.order.contract_id == UK_BL_MAR_25:
                raise RuntimeError("db down")

        dispatcher = _dispatcher(persist)
        with pytest.raises(RuntimeError):
            await dispatcher.submit(limit_order(uuid4(), OrderSide.BUY, "100"))

        # Test
        de = limit_order(
            uuid4(),
            OrderSide.BUY,
            "100",
            contract=DE_BL_MAR_25,
        )
        placed = await dispatcher.submit(de)

        # Validation
        assert placed.order.id == de.id
        with pytest.raises(ContractHaltedError):
            await dispatcher.submit(limit_order(uuid4(), OrderSide.BUY, "100"))

    async def test_an_order_matches_the_book_as_persisted_by_the_previous_cycle(self):
        # Setup: two buys race for one resting sell while each cycle awaits its persist
        async def slow_persist(_: AddOrderResult):
            await asyncio.sleep(0.01)

        dispatcher = _dispatcher(slow_persist)
        await dispatcher.submit(limit_order(uuid4(), OrderSide.SELL, "100", "10"))
        buys = [limit_order(uuid4(), OrderSide.BUY, "100", "10") for _ in range(2)]

        # Test
        results = await asyncio.gather(*(dispatcher.submit(b) for b in buys))

        # Validation
        assert [len(r.trades) for r in results] == [1, 0]

    async def test_cancel_removes_a_resting_order(self):
        # Setup
        dispatcher = _dispatcher()
        sell = limit_order(uuid4(), OrderSide.SELL, "100")
        await dispatcher.submit(sell)

        # Test
        cancelled = await dispatcher.cancel(sell.id)

        # Validation
        assert cancelled is not None
        assert cancelled.status == ProcessedOrderStatus.CANCELLED
        assert dispatcher.engine.get_order(sell.id) is None

    async def test_cancel_of_an_unknown_order_returns_none(self):
        assert await _dispatcher().cancel(uuid4()) is None

    async def test_a_failed_persist_halts_the_contract(self):
        # Setup
        async def failing_persist(_: AddOrderResult):
            raise RuntimeError("db down")

        dispatcher = _dispatcher(failing_persist)
        sell = limit_order(uuid4(), OrderSide.SELL, "100")

        # Test
        with pytest.raises(RuntimeError):
            await dispatcher.submit(sell)

        # Validation: the book changed and Postgres did not, so nothing more is accepted
        with pytest.raises(ContractHaltedError, match=UK_BL_MAR_25):
            await dispatcher.submit(limit_order(uuid4(), OrderSide.BUY, "100"))
        with pytest.raises(ContractHaltedError):
            await dispatcher.cancel(sell.id)

    async def test_a_contract_is_refused_once_its_ownership_is_lost(self):
        # Setup
        lost = set()
        engine = MatchingEngine()
        engine.start(SEEDED_CONTRACTS)
        dispatcher = Dispatcher(engine, owned=lambda contract: contract not in lost)
        sell = limit_order(uuid4(), OrderSide.SELL, "100")
        await dispatcher.submit(sell)

        # Test
        lost.add(UK_BL_MAR_25)

        # Validation: another process may be writing it now; the others still serve
        with pytest.raises(ContractHaltedError):
            await dispatcher.cancel(sell.id)
        await dispatcher.submit(
            limit_order(uuid4(), OrderSide.BUY, "100", contract=DE_BL_MAR_25),
        )

    async def test_cancel_is_persisted(self):
        # Setup
        persisted = []

        async def persist_cancel(order):
            persisted.append(order.id)

        dispatcher = _dispatcher(persist_cancel=persist_cancel)
        sell = limit_order(uuid4(), OrderSide.SELL, "100")
        await dispatcher.submit(sell)

        # Test
        await dispatcher.cancel(sell.id)

        # Validation
        assert persisted == [sell.id]

    async def test_a_failed_cancel_persist_halts_the_order_s_contract_only(self):
        # Setup
        async def failing_persist_cancel(_):
            raise RuntimeError("db down")

        dispatcher = _dispatcher(persist_cancel=failing_persist_cancel)
        sell = limit_order(uuid4(), OrderSide.SELL, "100")
        await dispatcher.submit(sell)

        # Test
        with pytest.raises(RuntimeError):
            await dispatcher.cancel(sell.id)

        # Validation
        with pytest.raises(ContractHaltedError):
            await dispatcher.submit(limit_order(uuid4(), OrderSide.BUY, "100"))
        await dispatcher.submit(
            limit_order(uuid4(), OrderSide.BUY, "100", contract=DE_BL_MAR_25),
        )

    async def test_placed_at_follows_the_order_cycles_run_in(self):
        # Setup: built in one order, submitted in the other
        first_built = limit_order(uuid4(), OrderSide.BUY, "100")
        second_built = limit_order(uuid4(), OrderSide.BUY, "100")
        dispatcher = _dispatcher()

        # Test
        await dispatcher.submit(second_built)
        await dispatcher.submit(first_built)

        # Validation: recovery replays by placed_at, so it must match the queue
        assert second_built.placed_at < first_built.placed_at
        queue = dispatcher.engine.get_orders(UK_BL_MAR_25)
        assert [o.id for o in queue] == [second_built.id, first_built.id]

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
        orders = [limit_order(uuid4(), OrderSide.BUY, "100") for _ in clock_readings]

        # Test
        for order in orders:
            await dispatcher.submit(order)

        # Validation
        stamps = [o.placed_at for o in orders]
        assert all(a < b for a, b in pairwise(stamps))
        assert stamps[0] == NOW

    async def test_placed_at_is_per_contract(self):
        # Setup: a DE cycle far in the future does not push UK stamps forward
        readings = iter([NOW + timedelta(days=1), NOW])
        dispatcher = _dispatcher(clock=lambda: next(readings))
        de = limit_order(
            uuid4(),
            OrderSide.BUY,
            "100",
            contract=DE_BL_MAR_25,
        )
        uk = limit_order(uuid4(), OrderSide.BUY, "100")

        # Test
        await dispatcher.submit(de)
        await dispatcher.submit(uk)

        # Validation
        assert uk.placed_at == NOW

    async def test_continuing_after_an_older_stamp_keeps_the_newer_one(self):
        # Setup: continuing never moves a contract's stamps back
        dispatcher = _dispatcher(clock=lambda: NOW)
        dispatcher.continue_after(UK_BL_MAR_25, NOW + timedelta(seconds=2))

        # Test
        dispatcher.continue_after(UK_BL_MAR_25, NOW + timedelta(seconds=1))
        order = limit_order(uuid4(), OrderSide.BUY, "100")
        await dispatcher.submit(order)

        # Validation
        assert order.placed_at > NOW + timedelta(seconds=2)
