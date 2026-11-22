from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import ClassVar

from sqlalchemy import CheckConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.schema import ForeignKey
from sqlalchemy.types import DECIMAL, UUID, DateTime, String

from ctenex.core.db.base import AbstractBase
from ctenex.domain.engine.models import AMOUNT_DECIMALS, AMOUNT_DIGITS
from ctenex.domain.enums import (
    CancelReason,
    Commodity,
    DeliveryPeriod,
    OpenOrderStatus,
    OrderSide,
    OrderStatus,
    OrderType,
)

# Prices and quantities: exactly the digits the exchange allows
AMOUNT = DECIMAL(precision=AMOUNT_DIGITS, scale=AMOUNT_DECIMALS)


class BaseOrder(AbstractBase):
    """
    A generic model for orders. This is not a table in the database,
    but a base class for the 'Order', 'Bid', and 'Ask' classes.

    The 'status' column is meant to be implemented by the subclasses
    so they can set their own restrictions on the status.
    """

    __abstract__ = True

    contract_id: Mapped[str] = mapped_column(
        type_=String,
        nullable=False,
    )
    trader_id: Mapped[uuid.UUID] = mapped_column(
        type_=UUID(as_uuid=True),
        nullable=False,
    )
    side: Mapped[OrderSide] = mapped_column(
        type_=String,
        nullable=False,
    )
    type: Mapped[OrderType] = mapped_column(
        type_=String,
        nullable=False,
    )
    # Market orders have no price
    price: Mapped[Decimal | None] = mapped_column(
        type_=AMOUNT,
        nullable=True,
        index=True,
    )
    quantity: Mapped[Decimal] = mapped_column(
        type_=AMOUNT,
        nullable=False,
    )
    placed_at: Mapped[datetime] = mapped_column(
        nullable=False,
        type_=DateTime(timezone=True),
        server_default=func.now(),
        index=True,
    )


class ContractRow(AbstractBase):
    __tablename__ = "contracts"
    __table_args__: ClassVar = {"schema": "metadata"}

    contract_id: Mapped[str] = mapped_column(
        type_=String,
        unique=True,
    )
    commodity: Mapped[Commodity] = mapped_column(
        type_=String,
        nullable=False,
    )
    delivery_period: Mapped[DeliveryPeriod] = mapped_column(
        type_=String,
        nullable=False,
    )
    start_date: Mapped[datetime] = mapped_column(
        nullable=False,
    )
    end_date: Mapped[datetime] = mapped_column(
        nullable=False,
    )
    tick_size: Mapped[Decimal] = mapped_column(
        type_=AMOUNT,
        nullable=False,
    )
    contract_size: Mapped[Decimal] = mapped_column(
        type_=AMOUNT,
        nullable=False,
    )
    location: Mapped[str] = mapped_column(ForeignKey("metadata.countries.country_id"))
    quantity_unit: Mapped[str] = mapped_column(ForeignKey("metadata.units.unit_id"))
    currency: Mapped[str] = mapped_column(ForeignKey("metadata.currencies.currency_id"))


class Country(AbstractBase):
    __tablename__ = "countries"
    __table_args__: ClassVar = {"schema": "metadata"}

    country_id: Mapped[str] = mapped_column(
        type_=String,
        unique=True,
    )
    name: Mapped[str] = mapped_column(
        type_=String,
        nullable=False,
    )


class Unit(AbstractBase):
    __tablename__ = "units"
    __table_args__: ClassVar = {"schema": "metadata"}

    unit_id: Mapped[str] = mapped_column(
        type_=String,
        unique=True,
    )
    name: Mapped[str] = mapped_column(
        type_=String,
        nullable=False,
    )


class Currency(AbstractBase):
    __tablename__ = "currencies"
    __table_args__: ClassVar = {"schema": "metadata"}

    currency_id: Mapped[str] = mapped_column(
        type_=String,
        unique=True,
    )
    name: Mapped[str] = mapped_column(
        type_=String,
        nullable=False,
    )


# Book aggregate


class OrderRow(BaseOrder):
    __tablename__ = "orders"
    # The order rules of `ctenex.domain.rules.orders` that a row can hold, so a stored
    # order cannot break them either; nothing bounds the price's sign
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_orders_quantity_positive"),
        CheckConstraint(
            "(type = 'limit') = (price IS NOT NULL)",
            name="ck_orders_price_iff_limit",
        ),
        CheckConstraint(
            "remaining_quantity BETWEEN 0 AND quantity",
            name="ck_orders_remaining_within_quantity",
        ),
        CheckConstraint(
            "CASE status"
            " WHEN 'open' THEN remaining_quantity = quantity"
            " WHEN 'partially_filled' THEN remaining_quantity > 0"
            " AND remaining_quantity < quantity"
            " WHEN 'filled' THEN remaining_quantity = 0"
            " WHEN 'cancelled' THEN remaining_quantity > 0"
            " ELSE false END",
            name="ck_orders_status_agrees_with_remaining",
        ),
        CheckConstraint(
            "(status = 'cancelled') = (cancel_reason IS NOT NULL)",
            name="ck_orders_cancel_reason_iff_cancelled",
        ),
        # Only limit orders rest, so the rebuild reads live rows as limit orders
        CheckConstraint(
            "type = 'limit' OR status IN ('filled', 'cancelled')",
            name="ck_orders_market_never_rests",
        ),
        {"schema": "book"},
    )

    remaining_quantity: Mapped[Decimal] = mapped_column(
        type_=AMOUNT,
        nullable=False,
    )
    status: Mapped[OrderStatus] = mapped_column(
        type_=String,
        nullable=False,
        default=OpenOrderStatus.OPEN,
    )
    # Set exactly when the status is cancelled; a CHECK constraint in the schema keeps it so
    cancel_reason: Mapped[CancelReason | None] = mapped_column(
        type_=String,
        nullable=True,
    )


class BaseTrade(AbstractBase):
    __abstract__ = True

    id: Mapped[uuid.UUID] = mapped_column(
        type_=UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    contract_id: Mapped[str] = mapped_column(
        type_=String,
        nullable=False,
    )
    price: Mapped[Decimal] = mapped_column(
        type_=AMOUNT,
        nullable=False,
    )
    quantity: Mapped[Decimal] = mapped_column(
        type_=AMOUNT,
        nullable=False,
    )
    generated_at: Mapped[datetime] = mapped_column(
        type_=DateTime(timezone=True),
        default=func.now,
        nullable=False,
    )


class TradeRow(BaseTrade):
    __tablename__ = "trades"
    __table_args__: ClassVar = {"schema": "book"}

    buy_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("book.orders.id"))
    sell_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("book.orders.id"))

    bid = relationship(OrderRow, foreign_keys=[buy_order_id])
    ask = relationship(OrderRow, foreign_keys=[sell_order_id])


# History aggregate


class ProcessedOrder(BaseOrder):
    __abstract__ = True

    filled_at: Mapped[datetime] = mapped_column(
        type_=DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )
    status: Mapped[OrderStatus] = mapped_column(
        type_=String,
        nullable=False,
    )


class HistoricOrder(ProcessedOrder):
    __tablename__ = "historic_orders"
    __table_args__: ClassVar = {"schema": "history"}


class HistoricTrade(BaseTrade):
    __tablename__ = "trades_history"
    __table_args__: ClassVar = {"schema": "history"}

    buy_order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("history.historic_orders.id"),
    )
    sell_order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("history.historic_orders.id"),
    )

    bid = relationship(HistoricOrder, foreign_keys=[buy_order_id])
    ask = relationship(HistoricOrder, foreign_keys=[sell_order_id])
