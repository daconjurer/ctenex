from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from ctenex.core.db.async_session import get_async_session
from ctenex.domain.commands import CancelOrder, Cycle
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import ContractId, LastCycle
from ctenex.domain.enums import (
    CancelReason,
    OpenOrderStatus,
    OrderSide,
    OrderStatus,
    OrderType,
    ProcessedOrderStatus,
)
from ctenex.domain.persistence import reader
from ctenex.domain.persistence.reader import CommandReader, OrderReader
from ctenex.domain.persistence.tables import CommandRow, OrderRow
from ctenex.domain.persistence.writer import command_values
from ctenex.seed import DE_BL_MAR_25, UK_BL_MAR_25
from tests.fixtures.domain import journaled, limit_order, place_limit, place_market

pytestmark = pytest.mark.usefixtures("setup_and_teardown_db")

NOW = datetime(2025, 1, 1, tzinfo=UTC)


# What is left of 10 for each status, as the order rules (and the schema) want it
REMAINING = {
    OpenOrderStatus.OPEN: Decimal(10),
    OpenOrderStatus.PARTIALLY_FILLED: Decimal(4),
    ProcessedOrderStatus.FILLED: Decimal(0),
    ProcessedOrderStatus.CANCELLED: Decimal(4),
}


def _row(seconds: int, status: OrderStatus = OpenOrderStatus.OPEN, **overrides):
    order = limit_order(uuid4(), OrderSide.BUY, "100", "10")
    reason = CancelReason.USER if status == ProcessedOrderStatus.CANCELLED else None
    return OrderRow(
        **{
            **asdict(order),
            "placed_at": NOW + timedelta(seconds=seconds),
            "status": status,
            "remaining_quantity": REMAINING[status],
            "cancel_reason": reason,
            **overrides,
        },
    )


class TestStreamLiveOrders:
    async def test_streams_only_live_orders_in_time_priority_across_batches(
        self,
        monkeypatch,
    ):
        # Setup: stored out of time order, with orders that must not come back
        monkeypatch.setattr(reader, "LIVE_ORDERS_BATCH", 2)
        live = {
            s: _row(
                s,
                OpenOrderStatus.PARTIALLY_FILLED if s == 2 else OpenOrderStatus.OPEN,
            )
            for s in (3, 1, 5, 2, 4)  # insertion order differs from time priority
        }
        async with get_async_session() as session:
            session.add_all(
                journaled(
                    *live.values(),
                    _row(0, ProcessedOrderStatus.FILLED),
                    _row(0, ProcessedOrderStatus.CANCELLED),
                    _row(0, is_deleted=True),
                ),
            )
            await session.commit()

        # Test
        streamed = [
            o async for o in OrderReader(get_async_session).stream_live_orders()
        ]

        # Validation
        assert [o.id for o in streamed] == [live[s].id for s in sorted(live)]

    async def test_orders_placed_at_the_same_time_stream_by_id(self):
        # Setup: stored in descending id order, so the heap order is not the answer
        rows = sorted((_row(0) for _ in range(5)), key=lambda r: r.id, reverse=True)
        async with get_async_session() as session:
            session.add_all(journaled(*rows))
            await session.commit()

        # Test
        streamed = [
            o async for o in OrderReader(get_async_session).stream_live_orders()
        ]

        # Validation: the rebuild relies on the same order every time
        assert [o.id for o in streamed] == sorted(r.id for r in rows)


class TestOrdersReadBack:
    """The enum columns come back as strings, which compare equal to the enums."""

    async def test_a_streamed_order_has_every_column_and_enum_members(self):
        # Setup
        row = _row(0, OpenOrderStatus.PARTIALLY_FILLED)
        async with get_async_session() as session:
            session.add_all(journaled(row))
            await session.commit()

        # Test
        [order] = [o async for o in OrderReader(get_async_session).stream_live_orders()]

        # Validation
        assert asdict(order) == {name: getattr(row, name) for name in asdict(order)}
        assert (type(order.side), type(order.type), type(order.status)) == (
            OrderSide,
            OrderType,
            OpenOrderStatus,
        )


class TestCommandJournal:
    async def test_last_cycles_are_each_contract_s_highest_sequence_and_latest_time(
        self,
    ):
        # Setup: UK's highest sequence is not its latest time, as a bulk seed leaves it
        rows = [
            CommandRow(**command_values(_cycle(UK_BL_MAR_25, sequence, seconds)))
            for sequence, seconds in ((1, 5), (2, 9), (3, 7))
        ]
        rows.append(CommandRow(**command_values(_cycle(DE_BL_MAR_25, 1, 1))))
        async with get_async_session() as session:
            session.add_all(rows)
            await session.commit()

        # Test
        last = await CommandReader(get_async_session).last_cycles()

        # Validation
        assert last == {
            UK_BL_MAR_25: LastCycle(3, NOW + timedelta(seconds=9)),
            DE_BL_MAR_25: LastCycle(1, NOW + timedelta(seconds=1)),
        }

    async def test_gaps_are_the_sequences_each_contract_s_journal_skips(self):
        # Setup: UK lost 2 and 4 of 1 to 5; DE has no gap
        rows = [
            CommandRow(**command_values(_cycle(UK_BL_MAR_25, sequence, sequence)))
            for sequence in (1, 3, 5)
        ]
        rows += [
            CommandRow(**command_values(_cycle(DE_BL_MAR_25, sequence, sequence)))
            for sequence in (1, 2)
        ]
        async with get_async_session() as session:
            session.add_all(rows)
            await session.commit()

        # Test
        gaps = await CommandReader(get_async_session).gaps()

        # Validation
        assert gaps == {UK_BL_MAR_25: 2}

    async def test_a_contract_s_cycles_stream_back_in_sequence_as_journaled(
        self,
        monkeypatch,
    ):
        # Setup: one of each command, stored out of sequence, beside another contract's
        monkeypatch.setattr(reader, "COMMANDS_BATCH", 2)
        trader = uuid4()
        cycles = [
            Cycle(
                command=place_limit(trader, OrderSide.SELL, "100.5", "4"),
                sequence=1,
                at=NOW,
                engine_version=MatchingEngine.VERSION,
            ),
            Cycle(
                command=place_market(trader, OrderSide.BUY, "2"),
                sequence=2,
                at=NOW + timedelta(seconds=1),
                engine_version=MatchingEngine.VERSION,
            ),
            Cycle(
                command=CancelOrder(contract_id=UK_BL_MAR_25, order_id=1),
                sequence=3,
                at=NOW + timedelta(seconds=2),
                engine_version=MatchingEngine.VERSION,
            ),
        ]
        other = _cycle(DE_BL_MAR_25, 1, 0)
        async with get_async_session() as session:
            session.add_all(
                CommandRow(**command_values(c)) for c in [*reversed(cycles), other]
            )
            await session.commit()

        # Test
        streamed = [
            c
            async for c in CommandReader(get_async_session).stream_cycles(UK_BL_MAR_25)
        ]

        # Validation
        assert streamed == cycles


def _cycle(contract: ContractId, sequence: int, seconds: int):
    return Cycle(
        command=place_limit(uuid4(), OrderSide.BUY, "100", contract=contract),
        sequence=sequence,
        at=NOW + timedelta(seconds=seconds),
        engine_version=MatchingEngine.VERSION,
    )
