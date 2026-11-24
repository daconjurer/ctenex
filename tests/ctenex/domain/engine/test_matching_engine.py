import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from ctenex.domain.commands import CancelOrder
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import ContractId, Trade
from ctenex.domain.enums import (
    CancelReason,
    OpenOrderStatus,
    OrderSide,
    ProcessedOrderStatus,
)
from ctenex.domain.outcomes import CancelOrderOutcome, OrderNotLive
from ctenex.seed import DE_BL_MAR_25, SEEDED_CONTRACTS, UK_BL_MAR_25
from tests.fixtures.domain import place, place_limit, place_market


class TestMatchingEngine:
    def setup_method(self):
        """Create a fresh matching engine before each test."""
        self.matching_engine = MatchingEngine()
        self.matching_engine.start(SEEDED_CONTRACTS)

    def teardown_method(self):
        """Stop the matching engine after each test."""
        self.matching_engine.stop()

    def test_use_from_another_thread_is_refused(self):
        # Setup
        errors: list[BaseException] = []

        def from_another_thread():
            try:
                place(self.matching_engine, place_limit(uuid4(), OrderSide.BUY, "100"))
            except RuntimeError as e:
                errors.append(e)

        # Test
        thread = threading.Thread(target=from_another_thread)
        thread.start()
        thread.join()

        # Validation
        assert len(errors) == 1
        assert "not thread-safe" in str(errors[0])
        assert self.matching_engine.get_orders(UK_BL_MAR_25) == []

    def test_the_same_book_and_cycle_give_the_same_trades(self):
        # Setup: two engines given the same commands, numbers and times
        seller, buyer = uuid4(), uuid4()
        at = datetime(2025, 3, 1, tzinfo=UTC)
        cycles = [
            (place_limit(seller, OrderSide.SELL, "100", "4"), 1),
            (place_limit(seller, OrderSide.SELL, "101", "4"), 2),
            (place_limit(buyer, OrderSide.BUY, "101", "6"), 3),
        ]

        def trades_of_last_cycle() -> list[Trade]:
            engine = MatchingEngine()
            engine.start(SEEDED_CONTRACTS)
            outcomes = [
                engine.place_order(command, sequence=n, placed_at=at + timedelta(n))
                for command, n in cycles
            ]
            return outcomes[-1].trades

        # Test
        first, second = trades_of_last_cycle(), trades_of_last_cycle()

        # Validation: named by the cycle and their place in it, at the cycle's time
        assert first == second
        assert [(t.sequence, t.fill, t.sell_order_id) for t in first] == [
            (3, 1, 1),
            (3, 2, 2),
        ]
        assert {t.generated_at for t in first} == {at + timedelta(3)}

    def test_the_order_is_born_with_the_cycle_s_sequence_and_time(self):
        # Setup
        sequence, placed_at = 7, datetime(2025, 3, 1, tzinfo=UTC)
        command = place_limit(uuid4(), OrderSide.BUY, "100")

        # Test
        placed_order_outcome = self.matching_engine.place_order(
            command,
            sequence=sequence,
            placed_at=placed_at,
        )

        # Validation
        order = placed_order_outcome.order
        assert order.id == sequence
        assert order.placed_at == placed_at
        assert order.trader_id == command.trader_id
        assert order.quantity == command.quantity

    @pytest.mark.parametrize("side", [OrderSide.BUY, OrderSide.SELL])
    def test_limit_order_with_no_match_rests(self, side: OrderSide):
        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_limit(uuid4(), side, "100"),
        )

        # Validation
        order = placed_order_outcome.order
        assert order.status == OpenOrderStatus.OPEN
        assert order.remaining_quantity == order.quantity
        assert placed_order_outcome.trades == []
        assert order in self.matching_engine.get_orders(UK_BL_MAR_25)

    def test_match_limit_orders_exact_quantity(self):
        # Setup
        buy = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.BUY, "100"),
        ).order

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.SELL, "100"),
        )

        # Validation
        sell = placed_order_outcome.order
        assert buy.status == ProcessedOrderStatus.FILLED
        assert sell.status == ProcessedOrderStatus.FILLED
        assert buy.remaining_quantity == 0
        assert sell.remaining_quantity == 0

        # Both orders should be removed from the book
        assert self.matching_engine.get_orders(UK_BL_MAR_25) == []

    def test_match_limit_orders_with_partial_fill_of_buy_order(self):
        # Setup
        buy = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.BUY, "100"),
        ).order

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.SELL, "100", "5"),
        )

        # Validation
        sell = placed_order_outcome.order
        assert buy.status == OpenOrderStatus.PARTIALLY_FILLED
        assert sell.status == ProcessedOrderStatus.FILLED
        assert buy.remaining_quantity == 5
        assert sell.remaining_quantity == 0

        # Buy order should remain in the book
        assert self.matching_engine.get_orders(UK_BL_MAR_25) == [buy]

    def test_match_limit_orders_with_partial_fill_of_sell_order(self):
        # Setup
        buy = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.BUY, "100"),
        ).order

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.SELL, "100", "15"),
        )

        # Validation
        sell = placed_order_outcome.order
        assert buy.status == ProcessedOrderStatus.FILLED
        assert sell.status == OpenOrderStatus.PARTIALLY_FILLED
        assert buy.remaining_quantity == 0
        assert sell.remaining_quantity == 5

        # Sell order should remain in the book
        assert self.matching_engine.get_orders(UK_BL_MAR_25) == [sell]

    def test_match_market_buy_order(self):
        # Setup
        sell = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.SELL, "100"),
        ).order

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_market(uuid4(), OrderSide.BUY),
        )

        # Validation
        assert placed_order_outcome.order.status == ProcessedOrderStatus.FILLED
        assert sell.status == ProcessedOrderStatus.FILLED

        # Book should be empty
        assert self.matching_engine.get_orders(UK_BL_MAR_25) == []

    def test_match_market_sell_order(self):
        # Setup
        buy = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.BUY, "100"),
        ).order

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_market(uuid4(), OrderSide.SELL, "5"),
        )

        # Validation
        assert placed_order_outcome.order.status == ProcessedOrderStatus.FILLED
        assert buy.status == OpenOrderStatus.PARTIALLY_FILLED
        assert buy.remaining_quantity == 5

    @pytest.mark.parametrize("side", [OrderSide.BUY, OrderSide.SELL])
    def test_market_order_remainder_is_cancelled_and_does_not_rest(
        self,
        side: OrderSide,
    ):
        # Setup
        resting_side = OrderSide.SELL if side == OrderSide.BUY else OrderSide.BUY
        place(self.matching_engine, place_limit(uuid4(), resting_side, "100", "4"))

        # Test
        placed_order_outcome = place(self.matching_engine, place_market(uuid4(), side))

        # Validation
        market = placed_order_outcome.order
        assert market.status == ProcessedOrderStatus.CANCELLED
        assert market.cancel_reason == CancelReason.MARKET_REMAINDER
        assert market.remaining_quantity == 6
        assert self.matching_engine.get_orders(UK_BL_MAR_25) == []

    def test_match_multiple_orders(self):
        # Setup
        sell1 = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.SELL, "100", "5"),
        ).order
        sell2 = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.SELL, "101", "5"),
        ).order

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_market(uuid4(), OrderSide.BUY, "8"),
        )

        # Validation
        buy = placed_order_outcome.order
        assert sell1.status == ProcessedOrderStatus.FILLED
        assert sell2.status == OpenOrderStatus.PARTIALLY_FILLED
        assert buy.status == ProcessedOrderStatus.FILLED
        assert buy.remaining_quantity == 0

    def test_price_time_priority_matching(self):
        # Setup: two sells at the same price, the first placed first
        sell1 = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.SELL, "100", "5"),
        ).order
        sell2 = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.SELL, "100", "5"),
        ).order

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_market(uuid4(), OrderSide.BUY, "7"),
        )

        # Validation
        buy = placed_order_outcome.order
        assert sell1.status == ProcessedOrderStatus.FILLED
        assert sell2.status == OpenOrderStatus.PARTIALLY_FILLED
        assert buy.status == ProcessedOrderStatus.FILLED
        assert buy.remaining_quantity == 0

    def test_trades_are_of_the_orders_contract(self):
        # Setup
        place(self.matching_engine, place_limit(uuid4(), OrderSide.BUY, "100"))

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.SELL, "100"),
        )

        # Validation
        assert len(placed_order_outcome.trades) == 1
        assert all(t.contract_id == UK_BL_MAR_25 for t in placed_order_outcome.trades)

    @pytest.mark.parametrize(
        "side, resting_price, incoming_price",
        [
            (OrderSide.BUY, "100", "99"),  # a bid below the ask
            (OrderSide.SELL, "100", "101"),  # an ask above the bid
        ],
    )
    def test_limit_order_respects_its_price(
        self,
        side: OrderSide,
        resting_price: str,
        incoming_price: str,
    ):
        # Setup
        resting_side = OrderSide.SELL if side == OrderSide.BUY else OrderSide.BUY
        resting = place(
            self.matching_engine,
            place_limit(uuid4(), resting_side, resting_price, "5"),
        ).order

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_limit(uuid4(), side, incoming_price, "5"),
        )

        # Validation
        incoming = placed_order_outcome.order
        assert incoming.status == OpenOrderStatus.OPEN
        assert resting.status == OpenOrderStatus.OPEN
        assert incoming.remaining_quantity == 5
        assert resting.remaining_quantity == 5

        # Both orders should remain in the book
        orders = self.matching_engine.get_orders(UK_BL_MAR_25)
        assert len(orders) == 2
        assert incoming in orders
        assert resting in orders


class TestSelfMatchPrevention:
    def setup_method(self):
        self.matching_engine = MatchingEngine()
        self.matching_engine.start(SEEDED_CONTRACTS)

    def teardown_method(self):
        self.matching_engine.stop()

    @pytest.mark.parametrize("side", [OrderSide.BUY, OrderSide.SELL])
    def test_order_reaching_its_own_trader_is_cancelled_and_does_not_rest(
        self,
        side: OrderSide,
    ):
        # Setup
        trader = uuid4()
        resting_side = OrderSide.SELL if side == OrderSide.BUY else OrderSide.BUY
        own = place(
            self.matching_engine,
            place_limit(trader, resting_side, "100"),
        ).order

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_limit(trader, side, "100"),
        )

        # Validation
        incoming = placed_order_outcome.order
        assert placed_order_outcome.trades == []
        assert incoming.status == ProcessedOrderStatus.CANCELLED
        assert incoming.cancel_reason == CancelReason.SELF_TRADE
        assert self.matching_engine.get_order(incoming.contract_id, incoming.id) is None
        assert own.status == OpenOrderStatus.OPEN
        assert self.matching_engine.get_order(own.contract_id, own.id) is own

    def test_outcome_lists_the_resting_orders_the_cycle_changed(self):
        # Setup: a sell that will be filled and one that will be part-filled
        filled = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.SELL, "100", "5"),
        ).order
        partial = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.SELL, "101", "10"),
        ).order
        place(self.matching_engine, place_limit(uuid4(), OrderSide.SELL, "102"))

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.BUY, "101", "8"),
        )

        # Validation
        assert [o.id for o in placed_order_outcome.resting] == [
            filled.id,
            partial.id,
        ]

    @pytest.mark.parametrize("side", [OrderSide.BUY, OrderSide.SELL])
    def test_fills_before_reaching_the_own_order_stand(self, side: OrderSide):
        # Setup: another trader's order is ahead of the trader's own in the queue
        trader = uuid4()
        resting_side = OrderSide.SELL if side == OrderSide.BUY else OrderSide.BUY
        place(self.matching_engine, place_limit(uuid4(), resting_side, "100", "3"))
        own = place(
            self.matching_engine,
            place_limit(trader, resting_side, "100", "5"),
        ).order

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_limit(trader, side, "100", "5"),
        )

        # Validation: the trade stands, only the remainder is cancelled
        incoming = placed_order_outcome.order
        assert [t.quantity for t in placed_order_outcome.trades] == [Decimal(3)]
        assert incoming.status == ProcessedOrderStatus.CANCELLED
        assert incoming.remaining_quantity == Decimal(2)
        assert self.matching_engine.get_order(incoming.contract_id, incoming.id) is None
        assert own.remaining_quantity == Decimal(5)

    @pytest.mark.parametrize(
        "side, best_price, next_price",
        [
            (OrderSide.BUY, "99", "100"),  # asks: own at 99, other at 100
            (OrderSide.SELL, "101", "100"),  # bids: own at 101, other at 100
        ],
    )
    def test_own_order_at_best_price_blocks_the_next_price_level(
        self,
        side: OrderSide,
        best_price: str,
        next_price: str,
    ):
        # Setup: the only order at the best price is the trader's own
        trader = uuid4()
        resting_side = OrderSide.SELL if side == OrderSide.BUY else OrderSide.BUY
        place(self.matching_engine, place_limit(trader, resting_side, best_price))
        other = place(
            self.matching_engine,
            place_limit(uuid4(), resting_side, next_price),
        ).order

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_limit(trader, side, next_price),
        )

        # Validation
        assert placed_order_outcome.trades == []
        assert placed_order_outcome.order.status == ProcessedOrderStatus.CANCELLED
        assert other.status == OpenOrderStatus.OPEN

    @pytest.mark.parametrize("side", [OrderSide.BUY, OrderSide.SELL])
    def test_market_order_reaching_its_own_trader_is_cancelled(self, side: OrderSide):
        # Setup
        trader = uuid4()
        resting_side = OrderSide.SELL if side == OrderSide.BUY else OrderSide.BUY
        place(self.matching_engine, place_limit(trader, resting_side, "100"))

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_market(trader, side, "5"),
        )

        # Validation
        market = placed_order_outcome.order
        assert placed_order_outcome.trades == []
        assert market.status == ProcessedOrderStatus.CANCELLED
        assert market.cancel_reason == CancelReason.SELF_TRADE


class TestOrderLifecycle:
    def setup_method(self):
        self.matching_engine = MatchingEngine()
        self.matching_engine.start(SEEDED_CONTRACTS)

    def teardown_method(self):
        self.matching_engine.stop()

    def test_get_order_returns_resting_order(self):
        # Setup
        order = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.BUY, "100"),
        ).order

        # Test
        found = self.matching_engine.get_order(order.contract_id, order.id)

        # Validation
        assert found is order

    def test_get_order_unknown_returns_none(self):
        # Test
        found = self.matching_engine.get_order(UK_BL_MAR_25, 999_999_999)

        # Validation
        assert found is None

    def test_cancel_order_removes_it_from_the_book(self):
        # Setup
        order = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.BUY, "100"),
        ).order

        # Test
        cancel_order_result = self.matching_engine.cancel_order(
            CancelOrder(contract_id=order.contract_id, order_id=order.id),
        )

        # Validation
        assert isinstance(cancel_order_result, CancelOrderOutcome)
        assert cancel_order_result.order is order
        assert order.status == ProcessedOrderStatus.CANCELLED
        assert order.cancel_reason == CancelReason.USER
        assert self.matching_engine.get_orders(UK_BL_MAR_25) == []

    @pytest.mark.parametrize("contract", [DE_BL_MAR_25, "NO-SUCH"])
    def test_an_order_is_not_cancelled_under_another_contract(self, contract: str):
        # Setup
        order = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.BUY, "100"),
        ).order
        command = CancelOrder(contract_id=ContractId(contract), order_id=order.id)

        # Test
        cancel_order_result = self.matching_engine.cancel_order(command)

        # Validation
        assert cancel_order_result == OrderNotLive(
            contract_id=ContractId(contract),
            order_id=order.id,
        )
        assert self.matching_engine.get_order(ContractId(contract), order.id) is None
        assert self.matching_engine.get_order(UK_BL_MAR_25, order.id) is order
        assert order.status == OpenOrderStatus.OPEN

    def test_cancel_order_unknown_returns_none(self):
        # Test
        order_id = 999_999_999
        cancel_order_result = self.matching_engine.cancel_order(
            CancelOrder(contract_id=UK_BL_MAR_25, order_id=order_id),
        )

        # Validation
        assert cancel_order_result == OrderNotLive(
            contract_id=UK_BL_MAR_25,
            order_id=order_id,
        )

    def test_cancelled_order_is_not_matched(self):
        # Setup
        buy = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.BUY, "100"),
        ).order
        self.matching_engine.cancel_order(
            CancelOrder(contract_id=buy.contract_id, order_id=buy.id),
        )

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.SELL, "100"),
        )

        # Validation
        assert placed_order_outcome.trades == []
        assert placed_order_outcome.order.status == OpenOrderStatus.OPEN

    def test_filled_order_cannot_be_cancelled(self):
        # Setup
        buy = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.BUY, "100"),
        ).order
        place(self.matching_engine, place_limit(uuid4(), OrderSide.SELL, "100"))

        # Test
        cancel_order_result = self.matching_engine.cancel_order(
            CancelOrder(contract_id=buy.contract_id, order_id=buy.id),
        )

        # Validation
        assert cancel_order_result == OrderNotLive(
            contract_id=buy.contract_id,
            order_id=buy.id,
        )
        assert buy.status == ProcessedOrderStatus.FILLED

    def test_trades_name_the_orders_that_traded(self):
        # Setup
        buy = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.BUY, "100"),
        ).order
        place(self.matching_engine, place_limit(uuid4(), OrderSide.BUY, "90"))

        # Test
        placed_order_outcome = place(
            self.matching_engine,
            place_limit(uuid4(), OrderSide.SELL, "100"),
        )

        # Validation
        assert [
            (t.buy_order_id, t.sell_order_id) for t in placed_order_outcome.trades
        ] == [
            (buy.id, placed_order_outcome.order.id),
        ]
