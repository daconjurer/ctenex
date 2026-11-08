from dataclasses import field
from datetime import UTC, datetime
from decimal import Decimal
from typing import NewType
from uuid import UUID, uuid4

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


@dataclass(slots=True, kw_only=True)
class Order:
    """An order as the engine holds it: only what matching and the journal need.

    A slots dataclass rather than a Pydantic model, because every resting order lives
    in memory and every fill writes to it: it costs about 40% of the memory and writes
    are about 4 times cheaper. Pydantic's dataclass still validates the fields when an
    order is built, so stored rows convert themselves, but not when one is assigned.
    """

    id: UUID = field(default_factory=uuid4)
    contract_id: ContractId
    trader_id: UUID
    side: OrderSide
    type: OrderType
    # Required for limit orders, ignored for market orders
    price: Decimal | None = None
    quantity: Decimal
    status: OrderStatus = OpenOrderStatus.OPEN
    remaining_quantity: Decimal | None = None
    # Set exactly when the status is cancelled
    cancel_reason: CancelReason | None = None
    placed_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class Trade(BaseDomainModel):
    contract_id: str
    buy_order_id: UUID
    sell_order_id: UUID
    price: Decimal
    quantity: Decimal
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "contract_id": "UK-POWER-MAR-2025",
                "buy_order_id": "a15e9c9f-8dce-4ae0-8a7a-5ca1aa0498e2",
                "sell_order_id": "b23f8d7e-5c1a-4b89-9d2e-7a5fb1234567",
                "price": 152.25,
                "quantity": 3.0,
            },
        },
    )

    # Only read in debug logs
    # pragma: no mutate start
    def __str__(self) -> str:
        return (
            "Trade("
            f"id={self.id}, "
            f"contract_id={self.contract_id}, "
            f"buy_order_id={self.buy_order_id}, "
            f"sell_order_id={self.sell_order_id}, "
            f"price={self.price}, "
            f"quantity={self.quantity}, "
            f"generated_at={self.generated_at}"
            ")"
        )
        # pragma: no mutate end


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
