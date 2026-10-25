from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from ctenex.domain.contracts import ContractCode
from ctenex.domain.entities import (
    OpenOrderStatus,
    OrderSide,
    OrderType,
    ProcessedOrderStatus,
)
from ctenex.domain.exceptions import OrderNotCancellableError
from ctenex.domain.matching_engine.model import matching_engine
from ctenex.domain.order_book.order.model import Order
from ctenex.domain.order_book.order.reader import OrderFilter
from tests.fixtures.db import (
    async_session,  # noqa: F401
    engine,  # noqa: F401
    setup_and_teardown_db,  # noqa: F401
)
from tests.fixtures.domain import (
    limit_buy_order,  # noqa: F401
    limit_order,
    limit_sell_order,  # noqa: F401
    market_buy_order,  # noqa: F401
    market_sell_order,  # noqa: F401
    second_limit_sell_order,  # noqa: F401
    second_market_buy_order,  # noqa: F401
)


class TestMatchingEngine:
    def setup_method(self):
        """Create a fresh matching engine before each test."""
        self.matching_engine = matching_engine

    def teardown_method(self): ...

    async def test_add_limit_buy_order_no_match(
        self,
        limit_buy_order,  # noqa: F811
    ):
        """Test adding a limit buy order with no matching sells."""

        # Setup
        ...

        # Test
        placed_order, _ = await self.matching_engine.add_order(limit_buy_order)

        # Validation
        assert limit_buy_order.id == placed_order.id
        assert limit_buy_order.status == OpenOrderStatus.OPEN
        assert limit_buy_order.remaining_quantity == limit_buy_order.quantity
        assert limit_buy_order in await self.matching_engine.get_orders(
            filter=OrderFilter(
                contract_id=ContractCode.UK_BL_MAR_25,
            )
        )

    async def test_add_limit_sell_order_no_match(
        self,
        limit_sell_order,  # noqa: F811
    ):
        """Test adding a limit sell order with no matching buys."""

        # Setup
        ...

        # Test
        placed_order, _ = await self.matching_engine.add_order(limit_sell_order)

        # Validation
        assert limit_sell_order.id == placed_order.id
        assert limit_sell_order.status == OpenOrderStatus.OPEN
        assert limit_sell_order.remaining_quantity == limit_sell_order.quantity
        assert limit_sell_order in await self.matching_engine.get_orders(
            filter=OrderFilter(
                contract_id=ContractCode.UK_BL_MAR_25,
            )
        )

    async def test_match_limit_orders_exact_quantity(
        self,
        limit_buy_order,  # noqa: F811
        limit_sell_order,  # noqa: F811
    ):
        """Test matching limit orders with exact quantities."""

        # Setup
        limit_sell_order.quantity = limit_buy_order.quantity
        await self.matching_engine.add_order(limit_buy_order)

        # Test
        placed_order, _ = await self.matching_engine.add_order(limit_sell_order)

        # Validation
        assert limit_sell_order.id == placed_order.id

        filled_sell_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            limit_sell_order.id,
        )
        assert filled_sell_order is not None
        assert filled_sell_order.status == ProcessedOrderStatus.FILLED
        assert filled_sell_order.id == limit_sell_order.id

        filled_buy_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            limit_buy_order.id,
        )
        assert filled_buy_order is not None
        assert filled_buy_order.status == ProcessedOrderStatus.FILLED
        assert filled_buy_order.id == limit_buy_order.id

    async def test_match_limit_orders_with_partial_fill_of_buy_order(
        self,
        limit_buy_order,  # noqa: F811
        limit_sell_order,  # noqa: F811
    ):
        """Test matching limit orders where one buy order is partially filled."""

        # Setup
        limit_sell_order.quantity = Decimal("5.0")

        # Test
        await self.matching_engine.add_order(limit_buy_order)  # Quantity: 10.0
        placed_order, _ = await self.matching_engine.add_order(
            limit_sell_order
        )  # Quantity: 5.0

        # Validation
        assert limit_sell_order.id == placed_order.id

        filled_sell_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            limit_sell_order.id,
        )
        assert filled_sell_order is not None
        assert filled_sell_order.status == ProcessedOrderStatus.FILLED
        assert filled_sell_order.id == limit_sell_order.id
        assert filled_sell_order.remaining_quantity == 0

        filled_buy_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            limit_buy_order.id,
        )
        assert filled_buy_order is not None
        assert filled_buy_order.status == OpenOrderStatus.PARTIALLY_FILLED
        assert filled_buy_order.id == limit_buy_order.id
        assert filled_buy_order.remaining_quantity == 5.0

        # Both orders should remain in the book
        orders = await self.matching_engine.get_orders(
            filter=OrderFilter(
                contract_id=ContractCode.UK_BL_MAR_25,
            )
        )
        assert len(orders) == 2

    async def test_match_limit_orders_with_partial_fill_of_sell_order(
        self,
        limit_buy_order,  # noqa: F811
        second_limit_sell_order,  # noqa: F811
    ):
        """Test matching limit orders where one sell order is partially filled."""

        # Setup
        ...

        # Test
        await self.matching_engine.add_order(limit_buy_order)  # Quantity: 10.0
        placed_order, _ = await self.matching_engine.add_order(
            second_limit_sell_order
        )  # Quantity: 15.0

        # Validation
        assert second_limit_sell_order.id == placed_order.id

        filled_sell_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            second_limit_sell_order.id,
        )
        assert filled_sell_order is not None
        assert filled_sell_order.status == OpenOrderStatus.PARTIALLY_FILLED
        assert filled_sell_order.remaining_quantity == 5.0

        filled_buy_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            limit_buy_order.id,
        )
        assert filled_buy_order is not None
        assert filled_buy_order.status == ProcessedOrderStatus.FILLED
        assert filled_buy_order.id == limit_buy_order.id
        assert filled_buy_order.remaining_quantity == 0

        # Both orders should remain in the book
        orders = await self.matching_engine.get_orders(
            filter=OrderFilter(
                contract_id=ContractCode.UK_BL_MAR_25,
            )
        )
        assert len(orders) == 2

    async def test_match_market_buy_order(
        self,
        limit_sell_order,  # noqa: F811
        market_buy_order,  # noqa: F811
    ):
        """Test matching a market buy order against existing sell order."""

        # Setup
        await self.matching_engine.add_order(limit_sell_order)

        # Test
        placed_order, _ = await self.matching_engine.add_order(market_buy_order)

        # Validation
        assert market_buy_order.id == placed_order.id

        filled_buy_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            market_buy_order.id,
        )
        assert filled_buy_order is not None
        assert filled_buy_order.status == ProcessedOrderStatus.FILLED
        assert filled_buy_order.id == market_buy_order.id
        assert filled_buy_order.remaining_quantity == 0

        filled_sell_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            limit_sell_order.id,
        )
        assert filled_sell_order is not None
        assert filled_sell_order.status == ProcessedOrderStatus.FILLED
        assert filled_sell_order.id == limit_sell_order.id
        assert filled_sell_order.remaining_quantity == 0

        # Both should remain in the book
        orders = await self.matching_engine.get_orders(
            filter=OrderFilter(
                contract_id=ContractCode.UK_BL_MAR_25,
            )
        )
        assert len(orders) == 2

    async def test_match_market_sell_order(
        self,
        limit_buy_order,  # noqa: F811
        market_sell_order,  # noqa: F811
    ):
        """Test matching a market sell order against existing buy orders."""

        # Setup
        await self.matching_engine.add_order(limit_buy_order)

        # Test
        placed_order, _ = await self.matching_engine.add_order(market_sell_order)

        # Validation
        assert market_sell_order.id == placed_order.id

        filled_sell_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            market_sell_order.id,
        )
        assert filled_sell_order is not None
        assert filled_sell_order.status == ProcessedOrderStatus.FILLED
        assert filled_sell_order.id == market_sell_order.id
        assert filled_sell_order.remaining_quantity == 0

        filled_buy_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            limit_buy_order.id,
        )
        assert filled_buy_order is not None
        assert filled_buy_order.status == OpenOrderStatus.PARTIALLY_FILLED
        assert filled_buy_order.id == limit_buy_order.id
        assert filled_buy_order.remaining_quantity == 5.0

        # Both orders should remain in the book
        orders = await self.matching_engine.get_orders(
            filter=OrderFilter(
                contract_id=ContractCode.UK_BL_MAR_25,
            )
        )
        assert len(orders) == 2

    async def test_match_multiple_orders(
        self,
        limit_sell_order,  # noqa: F811
        second_limit_sell_order,  # noqa: F811
        second_market_buy_order,  # noqa: F811
    ):
        """Test matching an order against multiple existing orders."""

        # Setup
        await self.matching_engine.add_order(limit_sell_order)
        await self.matching_engine.add_order(second_limit_sell_order)

        # Test
        placed_order, _ = await self.matching_engine.add_order(second_market_buy_order)

        # Validation
        assert second_market_buy_order.id == placed_order.id

        # Full fill of buy order
        filled_buy_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            second_market_buy_order.id,
        )
        assert filled_buy_order is not None
        assert filled_buy_order.status == ProcessedOrderStatus.FILLED
        assert filled_buy_order.id == second_market_buy_order.id
        assert filled_buy_order.remaining_quantity == 0

        # Full fill of sell order with quantity 5.0
        filled_sell_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            limit_sell_order.id,
        )
        assert filled_sell_order is not None
        assert filled_sell_order.status == ProcessedOrderStatus.FILLED
        assert filled_sell_order.remaining_quantity == 0

        # Partial fill of sell order with quantity 15.0
        filled_sell_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            second_limit_sell_order.id,
        )
        assert filled_sell_order is not None
        assert filled_sell_order.status == OpenOrderStatus.PARTIALLY_FILLED
        assert filled_sell_order.remaining_quantity == 10.0

    async def test_price_time_priority_matching(self):
        """Test orders are matched according to price-time priority."""

        # Setup
        sell1 = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        sell2 = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        await self.matching_engine.add_order(sell1)  # First order at 100.0
        await self.matching_engine.add_order(sell2)  # Second order at 100.0

        buy_order = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            quantity=Decimal("7.0"),
            placed_at=datetime.now(UTC),
        )

        # Test
        placed_order, _ = await self.matching_engine.add_order(buy_order)

        # Validation
        assert buy_order.id == placed_order.id

        filled_buy_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            buy_order.id,
        )
        assert filled_buy_order is not None
        assert filled_buy_order.status == ProcessedOrderStatus.FILLED
        assert filled_buy_order.id == buy_order.id
        assert filled_buy_order.remaining_quantity == 0.0

        filled_sell_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            sell1.id,
        )
        assert filled_sell_order is not None
        assert filled_sell_order.status == ProcessedOrderStatus.FILLED
        assert filled_sell_order.id == sell1.id
        assert filled_sell_order.remaining_quantity == 0.0

    async def test_time_priority_uses_placed_at_for_sell_side(self):
        """Resting asks at one price are matched by placed_at, not insertion order."""

        # Setup: the later-inserted ask was placed first
        now = datetime.now(UTC)
        late_ask = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=now,
        )
        early_ask = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=now - timedelta(seconds=1),
        )
        await self.matching_engine.add_order(late_ask)
        await self.matching_engine.add_order(early_ask)

        buy_order = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            quantity=Decimal("5.0"),
            placed_at=now,
        )

        # Test
        _, trades = await self.matching_engine.add_order(buy_order)

        # Validation
        assert [t.sell_order_id for t in trades] == [early_ask.id]

    async def test_time_priority_uses_placed_at_for_buy_side(self):
        """Resting bids at one price are matched by placed_at, not insertion order."""

        # Setup: the later-inserted bid was placed first
        now = datetime.now(UTC)
        late_bid = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=now,
        )
        early_bid = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=now - timedelta(seconds=1),
        )
        await self.matching_engine.add_order(late_bid)
        await self.matching_engine.add_order(early_bid)

        sell_order = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.MARKET,
            quantity=Decimal("5.0"),
            placed_at=now,
        )

        # Test
        _, trades = await self.matching_engine.add_order(sell_order)

        # Validation
        assert [t.buy_order_id for t in trades] == [early_bid.id]

    async def test_get_trades(
        self,
        limit_buy_order,  # noqa: F811
        limit_sell_order,  # noqa: F811
    ):
        """Test retrieving trades for a specific contract."""

        # Setup
        await self.matching_engine.add_order(limit_buy_order)
        await self.matching_engine.add_order(limit_sell_order)

        # Test
        trades = await self.matching_engine.get_trades_by_order(
            limit_buy_order.id,
        )

        # Validation
        assert trades is not None
        assert len(trades) == 1
        assert all(t.contract_id == ContractCode.UK_BL_MAR_25 for t in trades)

    async def test_trade_price_uses_resting_sell_price(self):
        """Test trade price equals the resting sell order's price."""

        # Setup
        sell_order = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("99.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        await self.matching_engine.add_order(sell_order)

        buy_order = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )

        # Test
        await self.matching_engine.add_order(buy_order)

        # Validation
        trades = await self.matching_engine.get_trades_by_order(
            buy_order.id,
        )
        assert len(trades) == 1
        assert trades[0].price == Decimal("99.0")

    async def test_trade_price_uses_resting_buy_price(self):
        """Test trade price equals the resting buy order's price."""

        # Setup
        buy_order = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("101.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        await self.matching_engine.add_order(buy_order)

        sell_order = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )

        # Test
        await self.matching_engine.add_order(sell_order)

        # Validation
        trades = await self.matching_engine.get_trades_by_order(
            sell_order.id,
        )
        assert len(trades) == 1
        assert trades[0].price == Decimal("101.0")

    async def test_trade_price_at_multiple_levels_for_buy(self):
        """Test partial fills at multiple ask levels produce trades at each resting price."""

        # Setup
        sell1 = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("99.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        sell2 = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        await self.matching_engine.add_order(sell1)
        await self.matching_engine.add_order(sell2)

        buy_order = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            quantity=Decimal("15.0"),
            placed_at=datetime.now(UTC),
        )

        # Test
        await self.matching_engine.add_order(buy_order)

        # Validation
        trades = await self.matching_engine.get_trades_by_order(
            buy_order.id,
        )
        assert len(trades) == 2
        assert trades[0].price == Decimal("99.0")
        assert trades[1].price == Decimal("100.0")

    async def test_trade_price_at_multiple_levels_for_sell(self):
        """Test partial fills at multiple bid levels produce trades at each resting price."""

        # Setup
        buy1 = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("101.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        buy2 = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        await self.matching_engine.add_order(buy1)
        await self.matching_engine.add_order(buy2)

        sell_order = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.MARKET,
            quantity=Decimal("15.0"),
            placed_at=datetime.now(UTC),
        )

        # Test
        await self.matching_engine.add_order(sell_order)

        # Validation
        trades = await self.matching_engine.get_trades_by_order(
            sell_order.id,
        )
        assert len(trades) == 2
        assert trades[0].price == Decimal("101.0")
        assert trades[1].price == Decimal("100.0")

    async def test_limit_buy_order_respects_price_limit(self):
        """Test that a limit buy order does not match with asks above its limit price."""

        # Setup
        sell_order = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        await self.matching_engine.add_order(sell_order)

        buy_order = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("99.0"),  # Lower than sell order price
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )

        # Test
        placed_order, _ = await self.matching_engine.add_order(buy_order)

        # Validation
        assert buy_order.id == placed_order.id
        assert buy_order.status == OpenOrderStatus.OPEN
        assert sell_order.status == OpenOrderStatus.OPEN
        assert buy_order.remaining_quantity == 5.0
        assert sell_order.remaining_quantity == 5.0

        # Both orders should remain in the book
        orders = await self.matching_engine.get_orders(
            filter=OrderFilter(
                contract_id=ContractCode.UK_BL_MAR_25,
            )
        )
        assert len(orders) == 2

        filled_buy_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            buy_order.id,
        )
        assert filled_buy_order is not None
        assert filled_buy_order.status == OpenOrderStatus.OPEN
        assert filled_buy_order.remaining_quantity == 5.0

        filled_sell_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            sell_order.id,
        )
        assert filled_sell_order is not None
        assert filled_sell_order.status == OpenOrderStatus.OPEN
        assert filled_sell_order.remaining_quantity == 5.0

    async def test_limit_sell_order_respects_price_limit(self):
        """Test that a limit sell order does not match with bids below its limit price."""

        # Setup
        buy_order = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )
        await self.matching_engine.add_order(buy_order)

        sell_order = Order(
            id=uuid4(),
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=uuid4(),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("101.0"),  # Higher than buy order price
            quantity=Decimal("5.0"),
            placed_at=datetime.now(UTC),
        )

        # Test
        placed_order, _ = await self.matching_engine.add_order(sell_order)

        # Validation
        assert sell_order.id == placed_order.id

        filled_buy_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            buy_order.id,
        )
        assert filled_buy_order is not None
        assert filled_buy_order.status == OpenOrderStatus.OPEN
        assert filled_buy_order.remaining_quantity == 5.0

        filled_sell_order = await self.matching_engine.get_order(
            ContractCode.UK_BL_MAR_25,
            sell_order.id,
        )
        assert filled_sell_order is not None
        assert filled_sell_order.status == OpenOrderStatus.OPEN
        assert filled_sell_order.remaining_quantity == 5.0

        # Both orders should remain in the book
        orders = await self.matching_engine.get_orders(
            filter=OrderFilter(
                contract_id=ContractCode.UK_BL_MAR_25,
            )
        )
        assert len(orders) == 2


class TestSelfMatchPrevention:
    def setup_method(self):
        self.matching_engine = matching_engine

    async def test_buy_order_does_not_match_own_sell_order(self):
        # Setup
        trader = uuid4()
        own_sell = limit_order(trader, OrderSide.SELL, "100")
        await self.matching_engine.add_order(own_sell)

        # Test
        buy = limit_order(trader, OrderSide.BUY, "100")
        _, trades = await self.matching_engine.add_order(buy)

        # Validation
        assert trades == []
        assert buy.status == OpenOrderStatus.OPEN
        assert own_sell.status == OpenOrderStatus.OPEN

    async def test_sell_order_does_not_match_own_buy_order(self):
        # Setup
        trader = uuid4()
        own_buy = limit_order(trader, OrderSide.BUY, "100")
        await self.matching_engine.add_order(own_buy)

        # Test
        sell = limit_order(trader, OrderSide.SELL, "100")
        _, trades = await self.matching_engine.add_order(sell)

        # Validation
        assert trades == []
        assert sell.status == OpenOrderStatus.OPEN
        assert own_buy.status == OpenOrderStatus.OPEN

    @pytest.mark.parametrize("side", [OrderSide.BUY, OrderSide.SELL])
    async def test_own_order_is_skipped_within_a_price_level(self, side: OrderSide):
        # Setup: the trader's own order is first in the queue
        trader = uuid4()
        resting_side = OrderSide.SELL if side == OrderSide.BUY else OrderSide.BUY
        own = limit_order(trader, resting_side, "100")
        other = limit_order(uuid4(), resting_side, "100")
        await self.matching_engine.add_order(own)
        await self.matching_engine.add_order(other)

        # Test
        incoming = limit_order(trader, side, "100")
        _, trades = await self.matching_engine.add_order(incoming)

        # Validation
        assert len(trades) == 1
        counterparty_ids = {trades[0].buy_order_id, trades[0].sell_order_id}
        assert other.id in counterparty_ids
        assert own.id not in counterparty_ids
        assert own.status == OpenOrderStatus.OPEN

    @pytest.mark.parametrize(
        "side, best_price, next_price",
        [
            (OrderSide.BUY, "99", "100"),  # asks: own at 99, other at 100
            (OrderSide.SELL, "101", "100"),  # bids: own at 101, other at 100
        ],
    )
    async def test_own_order_at_best_price_does_not_block_next_price_level(
        self, side: OrderSide, best_price: str, next_price: str
    ):
        # Setup: the only order at the best price is the trader's own
        trader = uuid4()
        resting_side = OrderSide.SELL if side == OrderSide.BUY else OrderSide.BUY
        own = limit_order(trader, resting_side, best_price)
        other = limit_order(uuid4(), resting_side, next_price)
        await self.matching_engine.add_order(own)
        await self.matching_engine.add_order(other)

        # Test
        incoming = limit_order(trader, side, next_price)
        _, trades = await self.matching_engine.add_order(incoming)

        # Validation
        assert len(trades) == 1
        assert trades[0].price == Decimal(next_price)
        assert own.status == OpenOrderStatus.OPEN


class TestOrderLifecycle:
    def setup_method(self):
        self.matching_engine = matching_engine

    async def test_cancel_order(self):
        # Setup
        order = limit_order(uuid4(), OrderSide.BUY, "100")
        await self.matching_engine.add_order(order)

        # Test
        cancelled = await self.matching_engine.cancel_order(order.id)

        # Validation
        assert cancelled is not None
        assert cancelled.status == ProcessedOrderStatus.CANCELLED

    async def test_cancel_order_unknown_returns_none(self):
        # Test
        cancelled = await self.matching_engine.cancel_order(uuid4())

        # Validation
        assert cancelled is None

    async def test_cancelled_order_is_not_matched(self):
        # Setup
        buy = limit_order(uuid4(), OrderSide.BUY, "100")
        await self.matching_engine.add_order(buy)
        await self.matching_engine.cancel_order(buy.id)

        # Test
        sell = limit_order(uuid4(), OrderSide.SELL, "100")
        _, trades = await self.matching_engine.add_order(sell)

        # Validation
        assert trades == []
        assert sell.status == OpenOrderStatus.OPEN

    @pytest.mark.parametrize("terminal", ["filled", "cancelled"])
    async def test_cancel_order_not_live_raises(self, terminal: str):
        # Setup
        buy = limit_order(uuid4(), OrderSide.BUY, "100")
        await self.matching_engine.add_order(buy)
        if terminal == "filled":
            await self.matching_engine.add_order(
                limit_order(uuid4(), OrderSide.SELL, "100")
            )
        else:
            await self.matching_engine.cancel_order(buy.id)

        # Test / Validation
        with pytest.raises(OrderNotCancellableError):
            await self.matching_engine.cancel_order(buy.id)

    async def test_filled_order_stays_filled_after_cancel_attempt(self):
        # Setup
        buy = limit_order(uuid4(), OrderSide.BUY, "100")
        await self.matching_engine.add_order(buy)
        await self.matching_engine.add_order(
            limit_order(uuid4(), OrderSide.SELL, "100")
        )

        # Test
        with pytest.raises(OrderNotCancellableError):
            await self.matching_engine.cancel_order(buy.id)

        # Validation
        stored = await self.matching_engine.get_order(buy.contract_id, buy.id)
        assert stored is not None
        assert stored.status == ProcessedOrderStatus.FILLED
