"""The rules every order meets by itself, whatever has happened to it since it was
placed. The types hold one more: only a limit order has a price.

A broken one is the exchange's error, never the sender's: an order that breaks a rule
here got past the command's rules or was changed wrongly after.
"""

from ctenex.domain.engine.models import Order
from ctenex.domain.enums import OpenOrderStatus, ProcessedOrderStatus
from ctenex.domain.exceptions import CoreException
from ctenex.domain.rules import Rule, broken_rules


class InvalidOrderError(CoreException):
    """An order breaks rules of its own: the exchange's error, never the sender's."""

    def __init__(self, *broken: str):
        super().__init__("; ".join(broken))
        self.broken = broken


def check_order(order: Order) -> None:
    """Raise `InvalidOrderError` with every rule `order` breaks."""
    if broken := broken_order_rules(order):
        raise InvalidOrderError(*broken)


def broken_order_rules(order: Order) -> tuple[str, ...]:
    """What `order` breaks; empty when it breaks nothing."""
    return broken_rules(_RULES, order)


def quantity_is_above_min(order: Order) -> str | None:
    if order.quantity <= 0:
        return "The quantity must be positive"
    return None


def remaining_is_within_quantity(order: Order) -> str | None:
    if not 0 <= order.remaining_quantity <= order.quantity:
        return "The remaining quantity must be within the quantity"
    return None


def status_agrees_with_remaining(order: Order) -> str | None:
    remaining, quantity = order.remaining_quantity, order.quantity
    match order.status:
        case OpenOrderStatus.OPEN:
            agrees = remaining == quantity
        case OpenOrderStatus.PARTIALLY_FILLED:
            agrees = 0 < remaining < quantity
        case ProcessedOrderStatus.FILLED:
            agrees = remaining == 0
        case ProcessedOrderStatus.CANCELLED:
            agrees = remaining > 0
    if not agrees:
        return (
            f"An order that is {order.status.value} cannot have {remaining} of "
            f"{quantity} remaining"
        )
    return None


def cancel_reason_exactly_when_cancelled(order: Order) -> str | None:
    if (order.status == ProcessedOrderStatus.CANCELLED) != (
        order.cancel_reason is not None
    ):
        return "Only a cancelled order has a cancel reason"
    return None


def placed_at_is_aware(order: Order) -> str | None:
    if order.placed_at.utcoffset() is None:
        return "The placing time must have a timezone"
    return None


_RULES: tuple[Rule[Order], ...] = (
    quantity_is_above_min,
    remaining_is_within_quantity,
    status_agrees_with_remaining,
    cancel_reason_exactly_when_cancelled,
    placed_at_is_aware,
)
