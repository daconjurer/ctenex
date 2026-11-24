from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel


class TradeResponse(BaseModel):
    contract_id: str
    buy_order_id: int
    sell_order_id: int
    price: Decimal
    quantity: Decimal
    generated_at: datetime
