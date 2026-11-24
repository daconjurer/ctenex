"""The commands the exchange acts on: intents to change its state, which it may refuse.

They are the domain's, whoever sends them: the API takes them as its request bodies,
and any other entry point (a gateway, a replay of the journal) would send the same.

Values: frozen, and refusing fields they do not have, so a typo or a price on a
market order is refused rather than dropped.
"""

from decimal import Decimal
from typing import Annotated, Literal, final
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
