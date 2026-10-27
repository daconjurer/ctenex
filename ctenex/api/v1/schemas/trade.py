from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel


class TradeResponse(BaseModel):
    contract_id: str
    buy_order_id: UUID
    sell_order_id: UUID
    price: Decimal
    quantity: Decimal
    generated_at: datetime
