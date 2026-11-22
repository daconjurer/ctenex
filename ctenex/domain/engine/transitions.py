"""Every change to an order: no other code sets an order's fields.

The engine decides, and these carry out its decision without checking it again, so a
fill stays a few writes. An order is checked once, when `accept` builds it.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from ctenex.domain.commands import PlaceLimitOrder, PlaceMarketOrder, PlaceOrder
from ctenex.domain.engine.models import LimitOrder, MarketOrder, Order
from ctenex.domain.enums import CancelReason, OpenOrderStatus, ProcessedOrderStatus
from ctenex.domain.rules.orders import check_order


def accept(command: PlaceOrder, *, order_id: UUID, placed_at: datetime) -> Order:
    """The order `command` places, open with nothing filled yet."""
    born = {
        "id": order_id,
        "contract_id": command.contract_id,
        "trader_id": command.trader_id,
        "side": command.side,
        "quantity": command.quantity,
        "remaining_quantity": command.quantity,
        "placed_at": placed_at,
    }
    match command:
        case PlaceLimitOrder(price=price):
            order = LimitOrder(**born, price=price)
        case PlaceMarketOrder():
            order = MarketOrder(**born)
    check_order(order)
    return order


def fill(order: Order, quantity: Decimal) -> None:
    """`order` trades `quantity` of what it has left."""
    order.remaining_quantity -= quantity
    order.status = (
        ProcessedOrderStatus.FILLED
        if order.remaining_quantity == 0
        else OpenOrderStatus.PARTIALLY_FILLED
    )


def cancel(order: Order, reason: CancelReason) -> None:
    """What `order` has left is cancelled, for `reason`."""
    order.status = ProcessedOrderStatus.CANCELLED
    order.cancel_reason = reason
