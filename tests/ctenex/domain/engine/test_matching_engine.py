import threading
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from ctenex.domain.commands import CancelOrder
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import Order
from ctenex.domain.enums import (
    OpenOrderStatus,
    OrderSide,
    OrderType,
    ProcessedOrderStatus,
)
from ctenex.domain.outcomes import CancelOrderOutcome, OrderNotLive
from ctenex.seed import SEEDED_CONTRACTS, UK_BL_MAR_25
from tests.fixtures.domain import limit_order


class TestMatchingEngine:
    def setup_method(self):
        """Create a fresh matching engine before each test."""
        self.matching_engine = MatchingEngine()
        self.matching_engine.start(SEEDED_CONTRACTS)

    def teardown_method(self):
        """Stop the matching engine after each test."""
        self.matching_engine.stop()

    def test_use_from_another_thread_is_refused(self, limit_buy_order):
        # Setup
        errors: list[BaseException] = []

        def from_another_thread():
            try:
                self.matching_engine.add_order(limit_buy_order)
            except RuntimeError as e:
                errors.append(e)

        # Test
        thread = threading.Thread(target=from_another_thread)
        thread.start()
        thread.join()

        # Validation
        assert len(errors) == 1
        assert "not thread-safe" in str(errors[0])
        assert self.matching_engine.get_orders(limit_buy_order.contract_id) == []

    def test_add_limit_buy_order_no_match(
        self,
        limit_buy_order,
    ):
        """Test adding a limit buy order with no matching sells."""

        # Setup

        # Test
        placed_order_outcome = self.matching_engine.add_order(limit_buy_order)

        # Validation
        assert limit_buy_order.id == placed_order_outcome.order.id
        assert limit_buy_order.status == OpenOrderStatus.OPEN
        assert limit_buy_order.remaining_quantity == limit_buy_order.quantity
        assert limit_buy_order in self.matching_engine.get_orders(
            UK_BL_MAR_25,
        )

    def test_add_limit_sell_order_no_match(
        self,
        limit_sell_order,
    ):
        """Test adding a limit sell order with no matching buys."""

        # Setup

        # Test
        placed_order_outcome = self.matching_engine.add_order(limit_sell_order)

        # Validation
        assert limit_sell_order.id == placed_order_outcome.order.id
        assert limit_sell_order.status == OpenOrderStatus.OPEN
        assert limit_sell_order.remaining_quantity == limit_sell_order.quantity
        assert limit_sell_order in self.matching_engine.get_orders(
            UK_BL_MAR_25,
        )

    def test_match_limit_orders_exact_quantity(
        self,
        limit_buy_order,
        limit_sell_order,
    ):
        """Test matching limit orders with exact quantities."""

        # Setup
        limit_sell_order.quantity = limit_buy_order.quantity
        self.matching_engine.add_order(limit_buy_order)

        # Test
        placed_order_outcome = self.matching_engine.add_order(limit_sell_order)

        # Validation
        assert limit_sell_order.id == placed_order_outcome.order.id
        assert limit_buy_order.status == ProcessedOrderStatus.FILLED
        assert limit_sell_order.status == ProcessedOrderStatus.FILLED
        assert limit_buy_order.remaining_quantity == 0
        assert limit_sell_order.remaining_quantity == 0

        # Both orders should be removed from the book
        assert len(self.matching_engine.get_orders(UK_BL_MAR_25)) == 0

    def test_match_limit_orders_with_partial_fill_of_buy_order(
        self,
        limit_buy_order,
        limit_sell_order,
    ):
        """Test matching limit orders where one buy order is partially filled."""

        # Setup
        limit_sell_order.quantity = Decimal("5.0")

        # Test
        self.matching_engine.add_order(limit_buy_order)  # Quantity: 10.0
        placed_order_outcome = self.matching_engine.add_order(
            limit_sell_order,
        )  # Quantity: 5.0

        # Validation
        assert limit_sell_order.id == placed_order_outcome.order.id
        assert limit_buy_order.status == OpenOrderStatus.PARTIALLY_FILLED
        assert limit_sell_order.status == ProcessedOrderStatus.FILLED
        assert limit_buy_order.remaining_quantity == 5.0
        assert limit_sell_order.remaining_quantity == 0

        # Buy order should remain in the book
        orders = self.matching_engine.get_orders(UK_BL_MAR_25)
        assert len(orders) == 1
        assert limit_buy_order in orders

    def test_match_limit_orders_with_partial_fill_of_sell_order(
        self,
        limit_buy_order,
        second_limit_sell_order,
    ):
        """Test matching limit orders where one sell order is partially filled."""

        # Setup

        # Test
        self.matching_engine.add_order(limit_buy_order)  # Quantity: 10.0
        placed_order_outcome = self.matching_engine.add_order(
            second_limit_sell_order,
        )  # Quantity: 15.0

        # Validation
        assert second_limit_sell_order.id == placed_order_outcome.order.id
        assert limit_buy_order.status == ProcessedOrderStatus.FILLED
        assert second_limit_sell_order.status == OpenOrderStatus.PARTIALLY_FILLED
        assert limit_buy_order.status == ProcessedOrderStatus.FILLED
        assert second_limit_sell_order.remaining_quantity == 5.0
        assert limit_buy_order.remaining_quantity == 0

        # Buy order should remain in the book
        orders = self.matching_engine.get_orders(UK_BL_MAR_25)
        assert len(orders) == 1
        assert second_limit_sell_order in orders

    def test_match_market_buy_order(
        self,
        limit_sell_order,
    ):
        """Test matching a market buy order against existing sell orders."""

        # Setup
        self.matching_engine.add_order(limit_sell_order)
        market_order = Order(
            id=uuid4(),
            contract_id=UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            quantity=Decimal("10.0"),
            placed_at=datetime.now(UTC),
        )

        # Test
        placed_order_outcome = self.matching_engine.add_order(market_order)

        # Validation
        assert market_order.id == placed_order_outcome.order.id
        assert market_order.status == ProcessedOrderStatus.FILLED
        assert limit_sell_order.status == ProcessedOrderStatus.FILLED

        # Book should be empty
        assert len(self.matching_engine.get_orders(UK_BL_MAR_25)) == 0

    def test_match_market_sell_order(
        self,
        limit_buy_order,
    ):
        """Test matching a market sell order against existing buy orders."""

        # Setup
        self.matching_engine.add_order(limit_buy_order)
        market_order = Order(
            id=uuid4(),
            contract_id=UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.MARKET,
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )

        # Test
        placed_order_outcome = self.matching_engine.add_order(market_order)

        # Validation
        assert market_order.id == placed_order_outcome.order.id
        assert market_order.status == ProcessedOrderStatus.FILLED
        assert limit_buy_order.status == OpenOrderStatus.PARTIALLY_FILLED
        assert limit_buy_order.remaining_quantity == 5.0

    def test_match_multiple_orders(self):
        """Test matching an order against multiple existing orders."""

        # Setup
        sell1 = Order(
            id=uuid4(),
            contract_id=UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        sell2 = Order(
            id=uuid4(),
            contract_id=UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("101.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        self.matching_engine.add_order(sell1)
        self.matching_engine.add_order(sell2)

        buy_order = Order(
            id=uuid4(),
            contract_id=UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            quantity=Decimal("8.0"),
            placed_at=datetime.now(UTC),
        )

        # Test
        placed_order_outcome = self.matching_engine.add_order(buy_order)

        # Validation
        assert buy_order.id == placed_order_outcome.order.id
        assert sell1.status == ProcessedOrderStatus.FILLED
        assert sell2.status == OpenOrderStatus.PARTIALLY_FILLED
        assert buy_order.status == ProcessedOrderStatus.FILLED
        assert buy_order.remaining_quantity == 0

    def test_price_time_priority_matching(self):
        """Test orders are matched according to price-time priority."""

        # Setup
        sell1 = Order(
            id=uuid4(),
            contract_id=UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        sell2 = Order(
            id=uuid4(),
            contract_id=UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        self.matching_engine.add_order(sell1)  # First order at 100.0
        self.matching_engine.add_order(sell2)  # Second order at 100.0

        buy_order = Order(
            id=uuid4(),
            contract_id=UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            quantity=Decimal("7.0"),
            placed_at=datetime.now(UTC),
        )

        # Test
        placed_order_outcome = self.matching_engine.add_order(buy_order)

        # Validation
        assert buy_order.id == placed_order_outcome.order.id
        assert sell1.status == ProcessedOrderStatus.FILLED
        assert sell2.status == OpenOrderStatus.PARTIALLY_FILLED
        assert buy_order.status == ProcessedOrderStatus.FILLED
        assert buy_order.remaining_quantity == 0.0

    def test_trades_are_of_the_orders_contract(
        self,
        limit_buy_order,
        limit_sell_order,
    ):
        # Setup
        self.matching_engine.add_order(limit_buy_order)

        # Test
        placed_order_outcome = self.matching_engine.add_order(limit_sell_order)

        # Validation
        assert len(placed_order_outcome.trades) == 1
        assert all(t.contract_id == UK_BL_MAR_25 for t in placed_order_outcome.trades)

    def test_limit_buy_order_respects_price_limit(self):
        """Test that a limit buy order does not match with asks above its limit price."""

        # Setup
        sell_order = Order(
            id=uuid4(),
            contract_id=UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        self.matching_engine.add_order(sell_order)

        buy_order = Order(
            id=uuid4(),
            contract_id=UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("99.0"),  # Lower than sell order price
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )

        # Test
        placed_order_outcome = self.matching_engine.add_order(buy_order)

        # Validation
        assert buy_order.id == placed_order_outcome.order.id
        assert buy_order.status == OpenOrderStatus.OPEN
        assert sell_order.status == OpenOrderStatus.OPEN
        assert buy_order.remaining_quantity == 5.0
        assert sell_order.remaining_quantity == 5.0

        # Both orders should remain in the book
        orders = self.matching_engine.get_orders(UK_BL_MAR_25)
        assert len(orders) == 2
        assert buy_order in orders
        assert sell_order in orders

    def test_limit_sell_order_respects_price_limit(self):
        """Test that a limit sell order does not match with bids below its limit price."""

        # Setup
        buy_order = Order(
            id=uuid4(),
            contract_id=UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        self.matching_engine.add_order(buy_order)

        sell_order = Order(
            id=uuid4(),
            contract_id=UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("101.0"),  # Higher than buy order price
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )

        # Test
        placed_order_outcome = self.matching_engine.add_order(sell_order)

        # Validation
        assert sell_order.id == placed_order_outcome.order.id
        assert buy_order.status == OpenOrderStatus.OPEN
        assert sell_order.status == OpenOrderStatus.OPEN
        assert buy_order.remaining_quantity == 5.0
        assert sell_order.remaining_quantity == 5.0

        # Both orders should remain in the book
        orders = self.matching_engine.get_orders(UK_BL_MAR_25)
        assert len(orders) == 2
        assert buy_order in orders
        assert sell_order in orders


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
        own = limit_order(trader, resting_side, "100")
        self.matching_engine.add_order(own)

        # Test
        incoming = limit_order(trader, side, "100")
        placed_order_outcome = self.matching_engine.add_order(incoming)

        # Validation
        assert placed_order_outcome.trades == []
        assert incoming.status == ProcessedOrderStatus.CANCELLED
        assert self.matching_engine.get_order(incoming.id) is None
        assert own.status == OpenOrderStatus.OPEN
        assert self.matching_engine.get_order(own.id) is own

    def test_outcome_lists_the_resting_orders_the_cycle_changed(self):
        # Setup: a sell that will be filled and one that will be part-filled
        filled = limit_order(uuid4(), OrderSide.SELL, "100", "5")
        partial = limit_order(uuid4(), OrderSide.SELL, "101", "10")
        untouched = limit_order(uuid4(), OrderSide.SELL, "102")
        for sell in (filled, partial, untouched):
            self.matching_engine.add_order(sell)

        # Test
        buy = limit_order(uuid4(), OrderSide.BUY, "101", "8")
        placed_order_outcome = self.matching_engine.add_order(buy)

        # Validation
        assert [o.id for o in placed_order_outcome.resting] == [filled.id, partial.id]

    @pytest.mark.parametrize("side", [OrderSide.BUY, OrderSide.SELL])
    def test_fills_before_reaching_the_own_order_stand(self, side: OrderSide):
        # Setup: another trader's order is ahead of the trader's own in the queue
        trader = uuid4()
        resting_side = OrderSide.SELL if side == OrderSide.BUY else OrderSide.BUY
        other = limit_order(uuid4(), resting_side, "100", "3")
        own = limit_order(trader, resting_side, "100", "5")
        self.matching_engine.add_order(other)
        self.matching_engine.add_order(own)

        # Test
        incoming = limit_order(trader, side, "100", "5")
        placed_order_outcome = self.matching_engine.add_order(incoming)

        # Validation: the trade stands, only the remainder is cancelled
        assert [t.quantity for t in placed_order_outcome.trades] == [Decimal(3)]
        assert incoming.status == ProcessedOrderStatus.CANCELLED
        assert incoming.remaining_quantity == Decimal(2)
        assert self.matching_engine.get_order(incoming.id) is None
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
        own = limit_order(trader, resting_side, best_price)
        other = limit_order(uuid4(), resting_side, next_price)
        self.matching_engine.add_order(own)
        self.matching_engine.add_order(other)

        # Test
        incoming = limit_order(trader, side, next_price)
        placed_order_outcome = self.matching_engine.add_order(incoming)

        # Validation
        assert placed_order_outcome.trades == []
        assert incoming.status == ProcessedOrderStatus.CANCELLED
        assert other.status == OpenOrderStatus.OPEN

    @pytest.mark.parametrize("side", [OrderSide.BUY, OrderSide.SELL])
    def test_market_order_reaching_its_own_trader_is_cancelled(self, side: OrderSide):
        # Setup
        trader = uuid4()
        resting_side = OrderSide.SELL if side == OrderSide.BUY else OrderSide.BUY
        self.matching_engine.add_order(limit_order(trader, resting_side, "100"))

        # Test
        market = Order(
            contract_id=UK_BL_MAR_25,
            trader_id=trader,
            side=side,
            type=OrderType.MARKET,
            quantity=Decimal(5),
        )
        placed_order_outcome = self.matching_engine.add_order(market)

        # Validation
        assert placed_order_outcome.trades == []
        assert market.status == ProcessedOrderStatus.CANCELLED


class TestOrderLifecycle:
    def setup_method(self):
        self.matching_engine = MatchingEngine()
        self.matching_engine.start(SEEDED_CONTRACTS)

    def teardown_method(self):
        self.matching_engine.stop()

    def test_get_order_returns_resting_order(self):
        # Setup
        order = limit_order(uuid4(), OrderSide.BUY, "100")
        self.matching_engine.add_order(order)

        # Test
        found = self.matching_engine.get_order(order.id)

        # Validation
        assert found is order

    def test_get_order_unknown_returns_none(self):
        # Test
        found = self.matching_engine.get_order(uuid4())

        # Validation
        assert found is None

    def test_cancel_order_removes_it_from_the_book(self):
        # Setup
        order = limit_order(uuid4(), OrderSide.BUY, "100")
        self.matching_engine.add_order(order)

        # Test
        cancel_order_result = self.matching_engine.cancel_order(
            CancelOrder(order_id=order.id),
        )

        # Validation
        assert cancel_order_result == CancelOrderOutcome(order=order)
        assert order.status == ProcessedOrderStatus.CANCELLED
        assert self.matching_engine.get_orders(UK_BL_MAR_25) == []

    def test_cancel_order_unknown_returns_none(self):
        # Test
        order_id = uuid4()
        cancel_order_result = self.matching_engine.cancel_order(
            CancelOrder(order_id=order_id),
        )

        # Validation
        assert cancel_order_result == OrderNotLive(order_id=order_id)

    def test_cancelled_order_is_not_matched(self):
        # Setup
        buy = limit_order(uuid4(), OrderSide.BUY, "100")
        self.matching_engine.add_order(buy)
        self.matching_engine.cancel_order(CancelOrder(order_id=buy.id))

        # Test
        sell = limit_order(uuid4(), OrderSide.SELL, "100")
        placed_order_outcome = self.matching_engine.add_order(sell)

        # Validation
        assert placed_order_outcome.trades == []
        assert sell.status == OpenOrderStatus.OPEN

    def test_filled_order_cannot_be_cancelled(self):
        # Setup
        buy = limit_order(uuid4(), OrderSide.BUY, "100")
        self.matching_engine.add_order(buy)
        self.matching_engine.add_order(limit_order(uuid4(), OrderSide.SELL, "100"))

        # Test
        cancel_order_result = self.matching_engine.cancel_order(
            CancelOrder(order_id=buy.id),
        )

        # Validation
        assert cancel_order_result == OrderNotLive(order_id=buy.id)
        assert buy.status == ProcessedOrderStatus.FILLED

    def test_trades_name_the_orders_that_traded(self):
        # Setup
        buy = limit_order(uuid4(), OrderSide.BUY, "100")
        sell = limit_order(uuid4(), OrderSide.SELL, "100")
        other = limit_order(uuid4(), OrderSide.BUY, "90")
        self.matching_engine.add_order(buy)
        self.matching_engine.add_order(other)

        # Test
        placed_order_outcome = self.matching_engine.add_order(sell)

        # Validation
        assert [
            (t.buy_order_id, t.sell_order_id) for t in placed_order_outcome.trades
        ] == [
            (buy.id, sell.id),
        ]
