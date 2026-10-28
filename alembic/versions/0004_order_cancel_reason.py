"""order cancel reason

Why an order was cancelled: set exactly when its status is cancelled.

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-28 10:00:00

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0004"
down_revision: Union[str, Sequence[str], None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "orders", sa.Column("cancel_reason", sa.String(), nullable=True), schema="book"
    )
    # Before the in-memory engine only a user cancel could produce a cancelled row
    op.execute(
        "UPDATE book.orders SET cancel_reason = 'user' WHERE status = 'cancelled'"
    )
    op.create_check_constraint(
        "ck_orders_cancel_reason_iff_cancelled",
        "orders",
        "(status = 'cancelled') = (cancel_reason IS NOT NULL)",
        schema="book",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        "ck_orders_cancel_reason_iff_cancelled", "orders", schema="book", type_="check"
    )
    op.drop_column("orders", "cancel_reason", schema="book")
