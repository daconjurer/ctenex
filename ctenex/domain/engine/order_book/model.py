from collections import OrderedDict, defaultdict
from decimal import Decimal

from sortedcontainers import SortedSet

from ctenex.domain.engine.models import ContractId, LimitOrder, OrderId
from ctenex.domain.enums import OrderSide


class OrderBook:
    """The resting orders of one contract, by price and time: only limit orders rest."""

    def __init__(self, contract_id: ContractId):
        self.contract_id = contract_id

        # Buy orders sorted by price (descending) and then by time (ascending)
        # Negative prices, so the set sorts descending
        self.bids: SortedSet[Decimal] = SortedSet()

        # Sell orders sorted by price (ascending) and then by time (ascending)
        self.asks: SortedSet[Decimal] = SortedSet()

        # Time-based queues at each price level, by order id: fills take the head and
        # cancels take any order, both in constant time
        self.bid_queues: defaultdict[Decimal, OrderedDict[OrderId, LimitOrder]] = (
            defaultdict(
                OrderedDict,
            )
        )
        self.ask_queues: defaultdict[Decimal, OrderedDict[OrderId, LimitOrder]] = (
            defaultdict(
                OrderedDict,
            )
        )

        # Fast lookup for orders by ID
        self.orders_by_id: dict[OrderId, LimitOrder] = {}

    def get_orders(self) -> list[LimitOrder]:
        return list(self.orders_by_id.values())

    def add_order(self, order: LimitOrder) -> OrderId:
        """Add an order to the appropriate side of the book."""

        self.orders_by_id[order.id] = order

        if order.side == OrderSide.BUY:
            self.bids.add(-order.price)
            self.bid_queues[order.price][order.id] = order
        else:
            self.asks.add(order.price)
            self.ask_queues[order.price][order.id] = order

        return order.id

    def remove_order(self, order_id: OrderId) -> LimitOrder | None:
        """Take an order off the book, or `None` if it is not resting here."""
        if order_id not in self.orders_by_id:
            return None

        order = self.orders_by_id[order_id]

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
        return order
