from typing import NamedTuple, Sequence

from ctenex.domain.order_book.order.model import Order
from ctenex.domain.order_book.trade.model import Trade


class AddOrderResult(NamedTuple):
    order: Order
    trades: list[Trade]
    # Resting orders this cycle changed (including those now filled and off the book)
    resting: Sequence[Order] = ()
