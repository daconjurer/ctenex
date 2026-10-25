from typing import NamedTuple

from ctenex.domain.order_book.order.model import Order
from ctenex.domain.order_book.trade.model import Trade


class AddOrderResult(NamedTuple):
    order: Order
    trades: list[Trade]
