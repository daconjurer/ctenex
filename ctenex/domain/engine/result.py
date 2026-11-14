from collections.abc import Sequence
from typing import NamedTuple

from ctenex.domain.engine.models import Order, Trade


class AddOrderResult(NamedTuple):
    order: Order
    trades: list[Trade]
    # Resting orders this cycle changed (including those now filled and off the book)
    resting: Sequence[Order] = ()
