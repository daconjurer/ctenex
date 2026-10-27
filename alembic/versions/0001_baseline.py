"""baseline

Revision ID: 0001
Revises:
Create Date: 2026-10-26 21:26:24.876618

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMAS = ("book", "history", "metadata")


def upgrade() -> None:
    """Upgrade schema."""
    for schema in SCHEMAS:
        op.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    op.create_table(
        "orders",
        sa.Column(
            "remaining_quantity", sa.DECIMAL(precision=5, scale=2), nullable=False
        ),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("contract_id", sa.String(), nullable=False),
        sa.Column("trader_id", sa.UUID(), nullable=False),
        sa.Column("side", sa.String(), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("price", sa.DECIMAL(precision=5, scale=2), nullable=False),
        sa.Column("quantity", sa.DECIMAL(precision=5, scale=2), nullable=False),
        sa.Column(
            "placed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        schema="book",
    )
    op.create_index(
        op.f("ix_book_orders_placed_at"),
        "orders",
        ["placed_at"],
        unique=False,
        schema="book",
    )
    op.create_index(
        op.f("ix_book_orders_price"), "orders", ["price"], unique=False, schema="book"
    )
    op.create_table(
        "historic_orders",
        sa.Column(
            "filled_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("contract_id", sa.String(), nullable=False),
        sa.Column("trader_id", sa.UUID(), nullable=False),
        sa.Column("side", sa.String(), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("price", sa.DECIMAL(precision=5, scale=2), nullable=False),
        sa.Column("quantity", sa.DECIMAL(precision=5, scale=2), nullable=False),
        sa.Column(
            "placed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        schema="history",
    )
    op.create_index(
        op.f("ix_history_historic_orders_filled_at"),
        "historic_orders",
        ["filled_at"],
        unique=False,
        schema="history",
    )
    op.create_index(
        op.f("ix_history_historic_orders_placed_at"),
        "historic_orders",
        ["placed_at"],
        unique=False,
        schema="history",
    )
    op.create_index(
        op.f("ix_history_historic_orders_price"),
        "historic_orders",
        ["price"],
        unique=False,
        schema="history",
    )
    op.create_table(
        "countries",
        sa.Column("country_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("country_id"),
        schema="metadata",
    )
    op.create_table(
        "trades",
        sa.Column("buy_order_id", sa.UUID(), nullable=False),
        sa.Column("sell_order_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("contract_id", sa.String(), nullable=False),
        sa.Column("price", sa.DECIMAL(precision=5, scale=2), nullable=False),
        sa.Column("quantity", sa.DECIMAL(precision=5, scale=2), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["buy_order_id"],
            ["book.orders.id"],
        ),
        sa.ForeignKeyConstraint(
            ["sell_order_id"],
            ["book.orders.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="book",
    )
    op.create_table(
        "trades_history",
        sa.Column("buy_order_id", sa.UUID(), nullable=False),
        sa.Column("sell_order_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("contract_id", sa.String(), nullable=False),
        sa.Column("price", sa.DECIMAL(precision=5, scale=2), nullable=False),
        sa.Column("quantity", sa.DECIMAL(precision=5, scale=2), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["buy_order_id"],
            ["history.historic_orders.id"],
        ),
        sa.ForeignKeyConstraint(
            ["sell_order_id"],
            ["history.historic_orders.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="history",
    )
    op.create_table(
        "contracts",
        sa.Column("contract_id", sa.String(), nullable=False),
        sa.Column("commodity", sa.String(), nullable=False),
        sa.Column("delivery_period", sa.String(), nullable=False),
        sa.Column("start_date", sa.DateTime(), nullable=False),
        sa.Column("end_date", sa.DateTime(), nullable=False),
        sa.Column("tick_size", sa.DECIMAL(precision=5, scale=2), nullable=False),
        sa.Column("contract_size", sa.DECIMAL(precision=5, scale=2), nullable=False),
        sa.Column("location", sa.String(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["location"],
            ["metadata.countries.country_id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("contract_id"),
        schema="metadata",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("contracts", schema="metadata")
    op.drop_table("trades_history", schema="history")
    op.drop_table("trades", schema="book")
    op.drop_table("countries", schema="metadata")
    op.drop_index(
        op.f("ix_history_historic_orders_price"),
        table_name="historic_orders",
        schema="history",
    )
    op.drop_index(
        op.f("ix_history_historic_orders_placed_at"),
        table_name="historic_orders",
        schema="history",
    )
    op.drop_index(
        op.f("ix_history_historic_orders_filled_at"),
        table_name="historic_orders",
        schema="history",
    )
    op.drop_table("historic_orders", schema="history")
    op.drop_index(op.f("ix_book_orders_price"), table_name="orders", schema="book")
    op.drop_index(op.f("ix_book_orders_placed_at"), table_name="orders", schema="book")
    op.drop_table("orders", schema="book")
    for schema in SCHEMAS:
        op.execute(f"DROP SCHEMA IF EXISTS {schema}")
