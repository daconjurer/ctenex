from decimal import Decimal
from uuid import uuid4

import pytest

from ctenex.domain.engine.models import ContractId
from ctenex.domain.engine.order_book.model import OrderBook
from ctenex.domain.enums import OpenOrderStatus, OrderSide
from ctenex.seed import UK_BL_MAR_25
from tests.fixtures.domain import limit_order


@pytest.fixture
def order_book():
    return OrderBook(contract_id=ContractId("TEST-CONTRACT"))


class TestOrderBook:
    def setup_method(self):
        self.order_book = OrderBook(contract_id=UK_BL_MAR_25)

    def test_add_limit_buy_order(
        self,
        limit_buy_order,
    ):
        """Test adding a limit buy order to the book."""

        # Setup

        # Test
        order_id = self.order_book.add_order(limit_buy_order)

        # Validation
        assert order_id == limit_buy_order.id
        assert self.order_book.orders_by_id[order_id] == limit_buy_order
        assert limit_buy_order.id in self.order_book.bid_queues[Decimal(100)]
        assert -Decimal(100) in self.order_book.bids

    def test_add_limit_sell_order(
        self,
        limit_sell_order,
    ):
        """Test adding a limit sell order to the book."""

        # Setup

        # Test
        order_id = self.order_book.add_order(limit_sell_order)

        # Validation
        assert order_id == limit_sell_order.id
        assert limit_sell_order.id in self.order_book.ask_queues[Decimal(100)]
        assert Decimal(100) in self.order_book.asks

    def test_remove_resting_buy_order(
        self,
        limit_buy_order,
    ):
        """Test taking an order off the book, which leaves its fields to the engine."""

        # Setup
        order_id = self.order_book.add_order(limit_buy_order)

        # Test
        removed_order = self.order_book.remove_order(order_id)

        # Validation
        assert removed_order is limit_buy_order
        assert limit_buy_order.status == OpenOrderStatus.OPEN
        assert order_id not in self.order_book.orders_by_id
        assert limit_buy_order.id not in self.order_book.bid_queues[Decimal(100)]
        assert -Decimal(100) not in self.order_book.bids

    def test_remove_resting_sell_order(
        self,
        limit_sell_order,
    ):
        """Test taking an order off the book, which leaves its fields to the engine."""

        # Setup
        order_id = self.order_book.add_order(limit_sell_order)

        # Test
        removed_order = self.order_book.remove_order(order_id)

        # Validation
        assert removed_order is limit_sell_order
        assert limit_sell_order.status == OpenOrderStatus.OPEN
        assert order_id not in self.order_book.orders_by_id
        assert limit_sell_order.id not in self.order_book.ask_queues[Decimal(100)]
        assert Decimal(100) not in self.order_book.asks

    def test_remove_nonexistent_order(self):
        """Test removing an order that is not in the book returns None."""

        # Setup

        # Test
        result = self.order_book.remove_order(999_999_999)

        # Validation
        assert result is None

    def test_get_orders_returns_all_orders(
        self,
        limit_buy_order,
        limit_sell_order,
    ):
        """Test get_orders returns all orders in the book."""

        # Setup

        # Test
        self.order_book.add_order(limit_buy_order)
        self.order_book.add_order(limit_sell_order)

        # Validation
        orders = self.order_book.get_orders()
        assert len(orders) == 2
        assert limit_buy_order in orders
        assert limit_sell_order in orders

    def test_get_orders_empty_book(self):
        """Test get_orders returns empty list for empty book."""

        # Setup

        # Test and validation
        assert self.order_book.get_orders() == []

    def test_price_time_priority_buy_orders(self):
        """Test buy orders are stored with price-time priority."""

        # Setup
        order1 = limit_order(uuid4(), OrderSide.BUY, "100.0", "10.0")
        order2 = limit_order(uuid4(), OrderSide.BUY, "101.0", "5.0")

        # Test
        self.order_book.add_order(order1)
        self.order_book.add_order(order2)

        # Validation
        # Higher price should be first in bids
        assert self.order_book.bids[0] == Decimal(-101)

    def test_price_time_priority_sell_orders(self):
        """Test sell orders are stored with price-time priority."""

        # Setup
        order1 = limit_order(uuid4(), OrderSide.SELL, "101.0", "10.0")
        order2 = limit_order(uuid4(), OrderSide.SELL, "100.0", "5.0")

        # Test
        self.order_book.add_order(order1)
        self.order_book.add_order(order2)

        # Validation
        # Lower price should be first in asks
        assert self.order_book.asks[0] == Decimal(100)
