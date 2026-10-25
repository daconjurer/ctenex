import asyncio
from uuid import uuid4

from ctenex.domain.engine.dispatcher import Dispatcher
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.result import AddOrderResult
from ctenex.domain.entities import OrderSide, ProcessedOrderStatus
from tests.fixtures.domain import limit_order


def _dispatcher(persist=None) -> Dispatcher:
    engine = MatchingEngine()
    engine.start()
    return Dispatcher(engine, persist)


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
