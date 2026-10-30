from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from ctenex.core.db.async_session import get_async_session
from ctenex.domain.enums import (
    CancelReason,
    OpenOrderStatus,
    OrderSide,
    OrderStatus,
    ProcessedOrderStatus,
)
from ctenex.domain.persistence import reader
from ctenex.domain.persistence.reader import OrderReader
from ctenex.domain.persistence.tables import OrderRow
from tests.fixtures.domain import limit_order

pytestmark = pytest.mark.usefixtures("setup_and_teardown_db")

NOW = datetime(2025, 1, 1, tzinfo=UTC)


def _row(seconds: int, status: OrderStatus = OpenOrderStatus.OPEN, **overrides):
    order = limit_order(uuid4(), OrderSide.BUY, "100")
    order.placed_at = NOW + timedelta(seconds=seconds)
    order.status = status
    if status == ProcessedOrderStatus.CANCELLED:
        order.cancel_reason = CancelReason.USER
    return OrderRow(
        **{**order.model_dump(), "remaining_quantity": order.quantity, **overrides},
    )


class TestStreamLiveOrders:
    async def test_streams_only_live_orders_in_time_priority_across_batches(
        self,
        monkeypatch,
    ):
        # Setup: stored out of time order, with orders that must not come back
        monkeypatch.setattr(reader, "LIVE_ORDERS_BATCH", 2)
        live = {
            s: _row(s)
            for s in (3, 1, 5, 2, 4)  # insertion order differs from time priority
        }
        live[2].status = OpenOrderStatus.PARTIALLY_FILLED
        async with get_async_session() as session:
            session.add_all(live.values())
            session.add_all(
                [
                    _row(0, ProcessedOrderStatus.FILLED),
                    _row(0, ProcessedOrderStatus.CANCELLED),
                    _row(0, is_deleted=True),
                ],
            )
            await session.commit()

        # Test
        streamed = [
            o async for o in OrderReader(get_async_session).stream_live_orders()
        ]

        # Validation
        assert [o.id for o in streamed] == [live[s].id for s in sorted(live)]
