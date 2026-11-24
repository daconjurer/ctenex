"""What the exchange answers a command with: an outcome, or a rejection.

A command is executed atomically: refused, and nothing changes (a rejection), or
carried out in full (an outcome), every change it caused standing or falling together.
For now an outcome holds the orders as the command left them; the events it caused
replace them (VS-240).

Only the core builds these, from values already checked where they entered, so they
are plain dataclasses: the type checker covers them, nothing validates them again.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import final

from ctenex.domain.engine.models import (
    ContractId,
    LimitOrder,
    Order,
    OrderId,
    Trade,
)


class Outcome:
    """A command executed atomically: every change it caused, standing together."""

    __slots__ = ()


class Rejection:
    """A command refused before it changed anything."""

    __slots__ = ()


# What a command handler answers: the command's outcome, or one of its rejections, as
# Rust's `Result<T, E>`; an exception is left for what no caller should handle
type Result[O: Outcome, R: Rejection] = O | R


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class PlaceOrderOutcome(Outcome):
    """What placing an order did: the order, its trades and the resting orders hit."""

    order: Order
    trades: list[Trade]
    # Resting orders this cycle changed (including those now filled and off the book)
    resting: Sequence[LimitOrder] = ()


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class CancelOrderOutcome(Outcome):
    """What cancelling an order did: the order, now cancelled."""

    order: LimitOrder


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class OrderNotLive(Rejection):
    """A cancel refused: the order is not resting in its contract's book.

    Unknown there, or ended: filled or cancelled already.
    """

    contract_id: ContractId
    order_id: OrderId
