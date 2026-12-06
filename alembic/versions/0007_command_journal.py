"""command journal

Every command the engine carries out is journaled in book.commands, in its cycle's
transaction, named by (contract_id, sequence) and with the cycle's time, so a contract's
commands replay its book and trades, on the version of the matching rules each was
applied with. Each order references the command that placed it.

The book tables are emptied first, as in 0006: no stored order has a journaled command,
and nothing is live yet.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-26 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AMOUNT = sa.DECIMAL(precision=5, scale=2)
ORDERS_COMMAND_FK = "orders_contract_id_id_fkey"


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("DELETE FROM book.trades")
    op.execute("DELETE FROM book.orders")
    op.create_table(
        "commands",
        sa.Column("contract_id", sa.String(), nullable=False),
        sa.Column("sequence", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("engine_version", sa.SmallInteger(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("trader_id", sa.UUID(), nullable=True),
        sa.Column("side", sa.String(), nullable=True),
        sa.Column("type", sa.String(), nullable=True),
        sa.Column("price", AMOUNT, nullable=True),
        sa.Column("quantity", AMOUNT, nullable=True),
        sa.Column("order_id", sa.BigInteger(), nullable=True),
        sa.CheckConstraint("sequence > 0", name="ck_commands_sequence_positive"),
        sa.CheckConstraint(
            "CASE kind"
            " WHEN 'place' THEN trader_id IS NOT NULL AND side IS NOT NULL"
            " AND type IS NOT NULL AND quantity IS NOT NULL AND order_id IS NULL"
            " WHEN 'cancel' THEN order_id IS NOT NULL AND trader_id IS NULL"
            " AND side IS NULL AND type IS NULL AND price IS NULL AND quantity IS NULL"
            " ELSE false END",
            name="ck_commands_fields_agree_with_kind",
        ),
        sa.CheckConstraint("quantity > 0", name="ck_commands_quantity_positive"),
        sa.CheckConstraint(
            "(type = 'limit') = (price IS NOT NULL)",
            name="ck_commands_price_iff_limit",
        ),
        sa.PrimaryKeyConstraint("contract_id", "sequence"),
        schema="book",
    )
    op.create_foreign_key(
        ORDERS_COMMAND_FK,
        "orders",
        "commands",
        ["contract_id", "id"],
        ["contract_id", "sequence"],
        source_schema="book",
        referent_schema="book",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(ORDERS_COMMAND_FK, "orders", schema="book")
    op.drop_table("commands", schema="book")
