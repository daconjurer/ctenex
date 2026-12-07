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


class CommandKind(str, Enum):
    """What a journaled command asks for; a place command's order type is its own column."""

    PLACE = "place"
    CANCEL = "cancel"


class CancelReason(str, Enum):
    USER = "user"
    SELF_TRADE = "self_trade"
    MARKET_REMAINDER = "market_remainder"


OrderStatus = OpenOrderStatus | ProcessedOrderStatus
