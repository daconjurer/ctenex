"""sequence ids

Orders and trades are named by their contract's sequence instead of a UUID: an order
by (contract_id, id), its id the sequence of the cycle that placed it, and a trade by
(contract_id, sequence, fill), the cycle that made it and its position in that cycle.

The history tables go: nothing used them since matching left the database. No rows are
carried over, as nothing is live yet: both ways empty the book tables first.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-23 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AMOUNT = sa.DECIMAL(precision=5, scale=2)


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_table("trades_history", schema="history")
    for index in ("price", "placed_at", "filled_at"):
        op.drop_index(
            f"ix_history_historic_orders_{index}",
            table_name="historic_orders",
            schema="history",
        )
    op.drop_table("historic_orders", schema="history")
    op.execute("DROP SCHEMA history")

    _empty_book()
    op.drop_constraint("trades_buy_order_id_fkey", "trades", schema="book")
    op.drop_constraint("trades_sell_order_id_fkey", "trades", schema="book")
    op.drop_constraint("trades_pkey", "trades", schema="book")
    op.drop_constraint("orders_pkey", "orders", schema="book")

    _replace(
        "orders",
        [sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False)],
    )
    op.create_primary_key("orders_pkey", "orders", ["contract_id", "id"], schema="book")

    for column in ("id", "buy_order_id", "sell_order_id"):
        op.drop_column("trades", column, schema="book")
    for column in (
        sa.Column("sequence", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("fill", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("buy_order_id", sa.BigInteger(), nullable=False),
        sa.Column("sell_order_id", sa.BigInteger(), nullable=False),
    ):
        op.add_column("trades", column, schema="book")
    op.create_primary_key(
        "trades_pkey",
        "trades",
        ["contract_id", "sequence", "fill"],
        schema="book",
    )
    for side in ("buy", "sell"):
        op.create_foreign_key(
            f"trades_contract_id_{side}_order_id_fkey",
            "trades",
            "orders",
            ["contract_id", f"{side}_order_id"],
            ["contract_id", "id"],
            source_schema="book",
            referent_schema="book",
        )


def downgrade() -> None:
    """Downgrade schema."""
    _empty_book()
    for side in ("buy", "sell"):
        op.drop_constraint(
            f"trades_contract_id_{side}_order_id_fkey",
            "trades",
            schema="book",
        )
    op.drop_constraint("trades_pkey", "trades", schema="book")
    op.drop_constraint("orders_pkey", "orders", schema="book")

    _replace("orders", [sa.Column("id", sa.UUID(), nullable=False)])
    op.create_primary_key("orders_pkey", "orders", ["id"], schema="book")

    for column in ("sequence", "fill", "buy_order_id", "sell_order_id"):
        op.drop_column("trades", column, schema="book")
    for column in (
        sa.Column("buy_order_id", sa.UUID(), nullable=False),
        sa.Column("sell_order_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
    ):
        op.add_column("trades", column, schema="book")
    op.create_primary_key("trades_pkey", "trades", ["id"], schema="book")
    for side in ("buy", "sell"):
        op.create_foreign_key(
            f"trades_{side}_order_id_fkey",
            "trades",
            "orders",
            [f"{side}_order_id"],
            ["id"],
            source_schema="book",
            referent_schema="book",
        )

    _create_history()


def _empty_book() -> None:
    op.execute("DELETE FROM book.trades")
    op.execute("DELETE FROM book.orders")


def _replace(table: str, columns: list[sa.Column]) -> None:
    """Swap a book table's key columns: the table is empty, so no value converts."""
    for column in columns:
        op.drop_column(table, column.name, schema="book")
        op.add_column(table, column, schema="book")


def _audit_columns() -> list[sa.Column]:
    return [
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
    ]


def _create_history() -> None:
    """The history tables as 0005 left them: the baseline's, with a nullable price."""
    op.execute("CREATE SCHEMA history")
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
        sa.Column("price", AMOUNT, nullable=True),
        sa.Column("quantity", AMOUNT, nullable=False),
        sa.Column(
            "placed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        *_audit_columns(),
        sa.PrimaryKeyConstraint("id"),
        schema="history",
    )
    for index in ("filled_at", "placed_at", "price"):
        op.create_index(
            f"ix_history_historic_orders_{index}",
            "historic_orders",
            [index],
            unique=False,
            schema="history",
        )
    op.create_table(
        "trades_history",
        sa.Column("buy_order_id", sa.UUID(), nullable=False),
        sa.Column("sell_order_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("contract_id", sa.String(), nullable=False),
        sa.Column("price", AMOUNT, nullable=False),
        sa.Column("quantity", AMOUNT, nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        *_audit_columns(),
        sa.ForeignKeyConstraint(["buy_order_id"], ["history.historic_orders.id"]),
        sa.ForeignKeyConstraint(["sell_order_id"], ["history.historic_orders.id"]),
        sa.PrimaryKeyConstraint("id"),
        schema="history",
    )
