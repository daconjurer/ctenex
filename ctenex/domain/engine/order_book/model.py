from collections import OrderedDict, defaultdict
from decimal import Decimal
from uuid import UUID

from sortedcontainers import SortedSet

from ctenex.domain.engine.models import ContractId, Order
from ctenex.domain.enums import (
    CancelReason,
    OrderSide,
    OrderType,
    ProcessedOrderStatus,
)


class OrderBook:
    def __init__(self, contract_id: ContractId):
        self.contract_id = contract_id

        # Buy orders sorted by price (descending) and then by time (ascending)
        # Negative prices, so the set sorts descending
        self.bids: SortedSet[Decimal] = SortedSet()

        # Sell orders sorted by price (ascending) and then by time (ascending)
        self.asks: SortedSet[Decimal] = SortedSet()

        # Time-based queues at each price level, by order id: fills take the head and
        # cancels take any order, both in constant time
        self.bid_queues: defaultdict[Decimal, OrderedDict[UUID, Order]] = defaultdict(
            OrderedDict,
        )
        self.ask_queues: defaultdict[Decimal, OrderedDict[UUID, Order]] = defaultdict(
            OrderedDict,
        )

        # Fast lookup for orders by ID
        self.orders_by_id: dict[UUID, Order] = {}

    def get_orders(self) -> list[Order]:
        return list(self.orders_by_id.values())

    def add_order(self, order: Order) -> UUID:
        """Add an order to the appropriate side of the book."""

        # For market orders, set price to infinity (buy) or 0 (sell) to ensure matching
        if order.type == OrderType.MARKET:
            order.price = (
                Decimal("999.99") if order.side == OrderSide.BUY else Decimal("0.00")
            )
        elif order.price is None:
            # pragma: no mutate start
            raise ValueError("Order must have a price")
            # pragma: no mutate end

        self.orders_by_id[order.id] = order

        if order.side == OrderSide.BUY:
            self.bids.add(-order.price)
            self.bid_queues[order.price][order.id] = order
        else:
            self.asks.add(order.price)
            self.ask_queues[order.price][order.id] = order

        return order.id

    def cancel_order(self, order_id: UUID) -> Order | None:
        """Cancel an order and remove it from the book."""
        if order_id not in self.orders_by_id:
            return None

        order = self.orders_by_id[order_id]

        if order.price is None:
            # pragma: no mutate start
            raise ValueError("Order cannot be cancelled as it has no price")
            # pragma: no mutate end

        # Remove from price queue
        if order.side == OrderSide.BUY:
            del self.bid_queues[order.price][order_id]
            if not self.bid_queues[order.price]:
                del self.bid_queues[order.price]
                self.bids.remove(-order.price)
        else:
            del self.ask_queues[order.price][order_id]
            if not self.ask_queues[order.price]:
                del self.ask_queues[order.price]
                self.asks.remove(order.price)

        # Remove from ID lookup
        del self.orders_by_id[order_id]

        order.status = ProcessedOrderStatus.CANCELLED
        order.cancel_reason = CancelReason.USER
        return order
