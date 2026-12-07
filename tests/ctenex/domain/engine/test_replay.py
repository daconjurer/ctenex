from datetime import UTC, datetime
from uuid import uuid4

import pytest

from ctenex.domain.commands import CancelOrder, Cycle, JournaledCommand
from ctenex.domain.engine.dispatcher import Dispatcher
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.replay import (
    ReplayDivergedError,
    ReplayVersionError,
    replay,
)
from ctenex.domain.enums import OrderSide
from ctenex.seed import DE_BL_MAR_25, SEEDED_CONTRACTS, UK_BL_MAR_25
from tests.fixtures.domain import place_limit, place_market


def _engine() -> MatchingEngine:
    engine = MatchingEngine()
    engine.start(SEEDED_CONTRACTS)
    return engine


def _books(engine: MatchingEngine):
    """Each book's resting orders in queue order, with what is left of each."""
    return {
        contract: [(o.id, o.remaining_quantity) for o in book.get_orders()]
        for contract, book in engine.order_books.items()
    }


class TestReplay:
    async def test_a_replayed_journal_makes_the_same_trades_and_book(self):
        # Setup: a dispatcher journaling every cycle it carries out
        journal: list[Cycle[JournaledCommand]] = []

        async def persist(cycle: Cycle[JournaledCommand], _: object) -> None:
            journal.append(cycle)

        dispatcher = Dispatcher(_engine(), persist, persist)
        seller, buyer = uuid4(), uuid4()
        trades = []
        for command in (
            place_limit(seller, OrderSide.SELL, "101", "5"),
            place_limit(seller, OrderSide.SELL, "100", "5"),
            place_limit(seller, OrderSide.SELL, "102", "5", contract=DE_BL_MAR_25),
            place_limit(buyer, OrderSide.BUY, "101", "7"),
            place_market(buyer, OrderSide.BUY, "2"),
            place_limit(buyer, OrderSide.BUY, "99", "3"),
        ):
            trades += (await dispatcher.submit(command)).trades
        await dispatcher.cancel(CancelOrder(contract_id=UK_BL_MAR_25, order_id=6))
        await dispatcher.cancel(CancelOrder(contract_id=UK_BL_MAR_25, order_id=6))

        # Test
        replayed = _engine()
        replayed_trades = replay(replayed, journal)

        # Validation
        assert len(trades) == 3
        assert replayed_trades == trades
        assert _books(replayed) == _books(dispatcher.engine)

    def test_a_journaled_cancel_of_an_order_not_resting_fails_the_replay(self):
        # Setup: the order it cancels was never placed in this replay
        cancel = CancelOrder(contract_id=UK_BL_MAR_25, order_id=1)
        at = datetime(2025, 1, 1, tzinfo=UTC)

        # Test and validation
        with pytest.raises(ReplayDivergedError, match=f"{UK_BL_MAR_25}: cycle 2"):
            replay(
                _engine(),
                [Cycle(command=cancel, sequence=2, at=at, engine_version=1)],
            )

    def test_a_cycle_applied_by_other_matching_rules_fails_the_replay(self):
        # Setup: a place command journaled by the next version of the rules
        engine = _engine()
        cycle = Cycle(
            command=place_limit(uuid4(), OrderSide.BUY, "100", "1"),
            sequence=1,
            at=datetime(2025, 1, 1, tzinfo=UTC),
            engine_version=engine.VERSION + 1,
        )

        # Test and validation: it is refused before it changes the book
        applied = f"cycle 1 was applied by engine version {engine.VERSION + 1}, not "
        with pytest.raises(ReplayVersionError, match=f"{applied}{engine.VERSION}$"):
            replay(engine, [cycle])
        assert _books(engine)[UK_BL_MAR_25] == []
