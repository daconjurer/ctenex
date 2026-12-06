from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import ClassVar

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, func
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.schema import ForeignKey
from sqlalchemy.types import (
    DECIMAL,
    UUID,
    BigInteger,
    DateTime,
    Integer,
    SmallInteger,
    String,
)

from ctenex.core.db.base import AbstractBase, Base, UUIDBase
from ctenex.domain.engine.models import AMOUNT_DECIMALS, AMOUNT_DIGITS
from ctenex.domain.enums import (
    CancelReason,
    CommandKind,
    Commodity,
    DeliveryPeriod,
    OpenOrderStatus,
    OrderSide,
    OrderStatus,
    OrderType,
)

# Prices and quantities: exactly the digits the exchange allows
AMOUNT = DECIMAL(precision=AMOUNT_DIGITS, scale=AMOUNT_DECIMALS)


class ContractRow(UUIDBase):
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


class Country(UUIDBase):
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


class Unit(UUIDBase):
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


class Currency(UUIDBase):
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


class CommandRow(Base):
    """A command the engine carried out, as the command journal stores it.

    Named by (contract, sequence), its cycle's number, with the cycle's time: read in
    sequence, a contract's commands replay its book and trades. A place command's
    order id is its sequence. Journal rows never change, so they carry no audit
    columns; refused commands are not journaled.
    """

    __tablename__ = "commands"
    __table_args__ = (
        CheckConstraint("sequence > 0", name="ck_commands_sequence_positive"),
        # Each kind has its own fields and none of the other's
        CheckConstraint(
            "CASE kind"
            " WHEN 'place' THEN trader_id IS NOT NULL AND side IS NOT NULL"
            " AND type IS NOT NULL AND quantity IS NOT NULL AND order_id IS NULL"
            " WHEN 'cancel' THEN order_id IS NOT NULL AND trader_id IS NULL"
            " AND side IS NULL AND type IS NULL AND price IS NULL AND quantity IS NULL"
            " ELSE false END",
            name="ck_commands_fields_agree_with_kind",
        ),
        CheckConstraint("quantity > 0", name="ck_commands_quantity_positive"),
        CheckConstraint(
            "(type = 'limit') = (price IS NOT NULL)",
            name="ck_commands_price_iff_limit",
        ),
        {"schema": "book"},
    )

    contract_id: Mapped[str] = mapped_column(type_=String, primary_key=True)
    sequence: Mapped[int] = mapped_column(
        type_=BigInteger,
        primary_key=True,
        autoincrement=False,
    )
    at: Mapped[datetime] = mapped_column(
        type_=DateTime(timezone=True),
        nullable=False,
    )
    # The version of the matching rules that applied it (`MatchingEngine.VERSION`)
    engine_version: Mapped[int] = mapped_column(type_=SmallInteger, nullable=False)
    kind: Mapped[CommandKind] = mapped_column(type_=String, nullable=False)
    # A place command's
    trader_id: Mapped[uuid.UUID | None] = mapped_column(
        type_=UUID(as_uuid=True),
        nullable=True,
    )
    side: Mapped[OrderSide | None] = mapped_column(type_=String, nullable=True)
    type: Mapped[OrderType | None] = mapped_column(type_=String, nullable=True)
    price: Mapped[Decimal | None] = mapped_column(type_=AMOUNT, nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(type_=AMOUNT, nullable=True)
    # A cancel command's: the order it cancels, in the same contract
    order_id: Mapped[int | None] = mapped_column(type_=BigInteger, nullable=True)


class OrderRow(AbstractBase):
    """An order as the journal stores it, named by its contract and its id.

    The id is the sequence number of the cycle that placed the order, unique only
    within its contract, and the order's place command is journaled under it.
    """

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
        # No order without the command that placed it, so the journal reaches past
        # every stored order and a rebuild numbers new cycles after all of them
        ForeignKeyConstraint(
            ["contract_id", "id"],
            ["book.commands.contract_id", "book.commands.sequence"],
        ),
        {"schema": "book"},
    )

    contract_id: Mapped[str] = mapped_column(type_=String, primary_key=True)
    id: Mapped[int] = mapped_column(
        type_=BigInteger,
        primary_key=True,
        autoincrement=False,
    )
    trader_id: Mapped[uuid.UUID] = mapped_column(
        type_=UUID(as_uuid=True),
        nullable=False,
    )
    side: Mapped[OrderSide] = mapped_column(type_=String, nullable=False)
    type: Mapped[OrderType] = mapped_column(type_=String, nullable=False)
    # Market orders have no price
    price: Mapped[Decimal | None] = mapped_column(
        type_=AMOUNT,
        nullable=True,
        index=True,
    )
    quantity: Mapped[Decimal] = mapped_column(type_=AMOUNT, nullable=False)
    placed_at: Mapped[datetime] = mapped_column(
        nullable=False,
        type_=DateTime(timezone=True),
        server_default=func.now(),
        index=True,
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


class TradeRow(AbstractBase):
    """A trade as the journal stores it, named by (contract, sequence, fill).

    `sequence` is the cycle that made it (in continuous trading, the incoming order's
    id) and `fill` its position in that cycle, from 1.
    """

    __tablename__ = "trades"
    __table_args__ = (
        ForeignKeyConstraint(
            ["contract_id", "buy_order_id"],
            ["book.orders.contract_id", "book.orders.id"],
        ),
        ForeignKeyConstraint(
            ["contract_id", "sell_order_id"],
            ["book.orders.contract_id", "book.orders.id"],
        ),
        {"schema": "book"},
    )

    contract_id: Mapped[str] = mapped_column(type_=String, primary_key=True)
    sequence: Mapped[int] = mapped_column(
        type_=BigInteger,
        primary_key=True,
        autoincrement=False,
    )
    fill: Mapped[int] = mapped_column(
        type_=Integer,
        primary_key=True,
        autoincrement=False,
    )
    buy_order_id: Mapped[int] = mapped_column(type_=BigInteger, nullable=False)
    sell_order_id: Mapped[int] = mapped_column(type_=BigInteger, nullable=False)
    price: Mapped[Decimal] = mapped_column(type_=AMOUNT, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(type_=AMOUNT, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        type_=DateTime(timezone=True),
        nullable=False,
    )
