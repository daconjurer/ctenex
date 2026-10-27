from enum import Enum


class Commodity(str, Enum):
    POWER = "power"
    NATURAL_GAS = "natural_gas"
    CRUDE_OIL = "crude_oil"


class DeliveryPeriod(str, Enum):
    HOURLY = "hourly"
    DAILY = "daily"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    YEARLY = "yearly"


class OrderSide(str, Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    LIMIT = "limit"
    MARKET = "market"


class OpenOrderStatus(str, Enum):
    OPEN = "open"
    PARTIALLY_FILLED = "partially_filled"


class ProcessedOrderStatus(str, Enum):
    FILLED = "filled"
    CANCELLED = "cancelled"


OrderStatus = OpenOrderStatus | ProcessedOrderStatus
