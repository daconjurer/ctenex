"""The commands the exchange acts on: intents to change its state, which it may refuse.

They are the domain's, whoever sends them: the API takes them as its request bodies,
and any other entry point (a gateway, a replay of the journal) would send the same.

Values: frozen, and refusing fields they do not have, so a typo or a price on a
market order is refused rather than dropped.
"""

import dataclasses
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Generic, Literal, TypeVar, final
from uuid import UUID

from pydantic import ConfigDict, Field
from pydantic.dataclasses import dataclass

from ctenex.domain.engine.models import ContractId, OrderId
from ctenex.domain.enums import OrderSide, OrderType

_COMMAND = ConfigDict(extra="forbid")


class Command:
    """An intent to change the exchange's state, which it may refuse."""

    __slots__ = ()


@final
@dataclass(frozen=True, slots=True, kw_only=True, config=_COMMAND)
class PlaceLimitOrder(Command):
    """Trade at `price` or better, and rest in the book for what cannot fill."""

    type: Literal[OrderType.LIMIT] = OrderType.LIMIT
    contract_id: ContractId
    trader_id: UUID
    side: OrderSide
    quantity: Decimal
    price: Decimal


@final
@dataclass(frozen=True, slots=True, kw_only=True, config=_COMMAND)
class PlaceMarketOrder(Command):
    """Trade at the prices of the orders met, and cancel what cannot fill."""

    type: Literal[OrderType.MARKET] = OrderType.MARKET
    contract_id: ContractId
    trader_id: UUID
    side: OrderSide
    quantity: Decimal


@final
@dataclass(frozen=True, slots=True, kw_only=True, config=_COMMAND)
class CancelOrder(Command):
    """Cancel what is left of a resting order: an order id is unique in its contract."""

    contract_id: ContractId
    order_id: OrderId


# Told apart by `type` when parsed
PlaceOrder = Annotated[
    PlaceLimitOrder | PlaceMarketOrder,
    Field(discriminator="type"),
]

# Every command a contract's cycle carries out, and so the command journal holds
type JournaledCommand = PlaceLimitOrder | PlaceMarketOrder | CancelOrder


# Covariant, so a place command's cycle is a journaled command's cycle. Declared, as
# Python 3.13's dataclass `__replace__` takes the field, so inference makes it invariant
C_co = TypeVar("C_co", bound=Command, covariant=True)


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Cycle(Generic[C_co]):  # noqa: UP046 - a PEP 695 parameter cannot declare variance
    """A command in its contract's cycle, as the command journal stores it.

    The shell gives a command its contract's next `sequence` and the cycle's time `at`
    under the contract's lock, so the journal, read in sequence, replays the contract.
    For a place command, `sequence` is its order's id and `at` its `placed_at`.
    `engine_version` is the version of the matching rules that applied it.

    A plain dataclass: only the shell builds one (the dispatcher, the journal's
    reader), from a command already validated.
    """

    command: C_co
    sequence: int
    at: datetime
    engine_version: int
