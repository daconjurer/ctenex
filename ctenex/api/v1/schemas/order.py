from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ctenex.api.v1.schemas.trade import TradeResponse
from ctenex.domain.enums import CancelReason, OrderSide, OrderStatus, OrderType


class _OrderRequest(BaseModel):
    contract_id: str
    trader_id: UUID
    side: OrderSide
    quantity: Decimal


class LimitOrderRequest(_OrderRequest):
    type: Literal[OrderType.LIMIT]
    price: Decimal


class MarketOrderRequest(_OrderRequest):
    """Trades at whatever the book holds, so it has no price; sending one is a 422."""

    model_config = ConfigDict(extra="forbid")

    type: Literal[OrderType.MARKET]


OrderAddRequest = Annotated[
    LimitOrderRequest | MarketOrderRequest,
    Field(discriminator="type"),
]


class OrderAddResponse(BaseModel):
    id: UUID
    contract_id: str
    trader_id: UUID
    side: OrderSide
    type: OrderType
    price: Decimal | None = None
    quantity: Decimal
    status: OrderStatus
    remaining_quantity: Decimal | None = None
    cancel_reason: CancelReason | None = None
    trades: list[TradeResponse] = Field(default_factory=list)


class OrderGetResponse(BaseModel):
    id: UUID
    contract_id: str
    trader_id: UUID
    side: OrderSide
    type: OrderType
    price: Decimal | None = None
    quantity: Decimal
    status: OrderStatus
    remaining_quantity: Decimal | None = None
    cancel_reason: CancelReason | None = None
    placed_at: datetime
