from datetime import datetime
from decimal import Decimal
from typing import Literal, NamedTuple, NewType, final
from uuid import UUID

from pydantic import ConfigDict, Field
from pydantic.dataclasses import dataclass

from ctenex.domain.base_model import BaseDomainModel
from ctenex.domain.enums import (
    CancelReason,
    Commodity,
    DeliveryPeriod,
    OpenOrderStatus,
    OrderSide,
    OrderStatus,
    OrderType,
)

# A contract's id, as stored in the contract registry (`metadata.contracts`). The
# registry is the source of truth for which contracts exist: the app builds its books,
# locks and ownership from it at startup, so onboarding a contract is data, not code.
ContractId = NewType("ContractId", str)

# An order's id: the sequence number of the cycle that placed it, unique only within
# its contract, so an order is named by (contract, id). Cycles of commands that place
# no order (cancels) take numbers too, so ids have gaps.
type OrderId = int


class LastCycle(NamedTuple):
    """How far a contract's journal reached, so its next cycle comes after it.

    The highest sequence and the latest time journaled for the contract.
    """

    sequence: int
    at: datetime


# How far each contract's journal reached, for the contracts that journaled any
type LastCycles = dict[ContractId, LastCycle]

# A price or quantity has at most 5 digits, 2 of them decimals, and the journal's
# columns are sized to match: anything larger cannot be stored
AMOUNT_DIGITS, AMOUNT_DECIMALS = 5, 2
MAX_AMOUNT = (
    Decimal(10) ** (AMOUNT_DIGITS - AMOUNT_DECIMALS) - Decimal(10) ** -AMOUNT_DECIMALS
)


# A field no order of the type has (a market order's price) is refused, not dropped
_ORDER = ConfigDict(extra="forbid")


@dataclass(slots=True, kw_only=True, eq=False)
class _OrderFields:
    """What every order carries, whatever its type.

    Orders are data only: their rules are checked in `ctenex.domain.rules`, and the
    engine changes them through `ctenex.domain.engine.transitions` alone.

    A slots dataclass rather than a Pydantic model, because every resting order lives
    in memory and every fill writes to it: it costs about 40% of the memory and writes
    are about 4 times cheaper. Pydantic's dataclass still validates the fields' types
    when an order is built, but not when one is assigned.

    An order is equal only to itself, as an entity is, rather than to any order with
    the same fields.
    """

    id: OrderId
    contract_id: ContractId
    trader_id: UUID
    side: OrderSide
    quantity: Decimal
    remaining_quantity: Decimal
    status: OrderStatus = OpenOrderStatus.OPEN
    # Set exactly when the status is cancelled
    cancel_reason: CancelReason | None = None
    placed_at: datetime


@final
@dataclass(slots=True, kw_only=True, eq=False, config=_ORDER)
class LimitOrder(_OrderFields):
    """Trades at its price or better, and rests in the book for what it cannot fill."""

    type: Literal[OrderType.LIMIT] = OrderType.LIMIT
    price: Decimal


@final
@dataclass(slots=True, kw_only=True, eq=False, config=_ORDER)
class MarketOrder(_OrderFields):
    """Trades at the prices of the orders it meets, and is cancelled for the rest."""

    type: Literal[OrderType.MARKET] = OrderType.MARKET


Order = LimitOrder | MarketOrder


@dataclass(slots=True, kw_only=True)
class Trade:
    """A fill, as the engine makes it and the journal stores it.

    Named by (contract, sequence, fill): the cycle that made it and its position in
    that cycle, from 1, so a replay of the same cycle names it the same way. Built once
    per fill: Postgres stamps the audit columns.
    """

    contract_id: ContractId
    sequence: int  # the cycle's; in continuous trading, the incoming order's id
    fill: int
    buy_order_id: OrderId
    sell_order_id: OrderId
    price: Decimal
    quantity: Decimal
    generated_at: datetime  # the cycle's time


class Contract(BaseDomainModel):
    external_id: str = Field(description="Unique identifier for the contract")
    commodity: Commodity
    delivery_period: DeliveryPeriod
    start_date: datetime
    end_date: datetime
    location: str = Field(description="Delivery location code (e.g., 'GB', 'DE')")
    tick_size: Decimal = Field(description="Minimum price movement")
    contract_size: Decimal = Field(
        description="Size of one contract unit in MW or equivalent",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "UK-POWER-MAR-2025",
                "commodity": "power",
                "delivery_period": "monthly",
                "start_date": "2025-03-01T00:00:00",
                "end_date": "2025-03-31T23:59:59",
                "location": "GB",
                "tick_size": 0.01,
                "contract_size": 1.0,
            },
        },
    )
