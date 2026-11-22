"""order rules

CHECK constraints for the order rules a row can hold, so a stored order cannot break
them either. Nothing bounds the price's sign, so negative prices need no migration.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-21 23:30:00

"""

from typing import Sequence, Union

from alembic import op

revision: str = "0005"
down_revision: Union[str, Sequence[str], None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONSTRAINTS = {
    "ck_orders_quantity_positive": "quantity > 0",
    "ck_orders_price_iff_limit": "(type = 'limit') = (price IS NOT NULL)",
    "ck_orders_remaining_within_quantity": "remaining_quantity BETWEEN 0 AND quantity",
    "ck_orders_status_agrees_with_remaining": (
        "CASE status"
        " WHEN 'open' THEN remaining_quantity = quantity"
        " WHEN 'partially_filled' THEN remaining_quantity > 0"
        " AND remaining_quantity < quantity"
        " WHEN 'filled' THEN remaining_quantity = 0"
        " WHEN 'cancelled' THEN remaining_quantity > 0"
        " ELSE false END"
    ),
    "ck_orders_market_never_rests": "type = 'limit' OR status IN ('filled', 'cancelled')",
}


def upgrade() -> None:
    """Upgrade schema."""
    # Before 0002 every order needed a price, so older market orders carry one
    op.execute("UPDATE book.orders SET price = NULL WHERE type = 'market'")
    # Any other row that breaks a rule fails the upgrade, to be looked at by hand
    for name, condition in CONSTRAINTS.items():
        op.create_check_constraint(name, "orders", condition, schema="book")


def downgrade() -> None:
    """Downgrade schema."""
    for name in reversed(CONSTRAINTS):
        op.drop_constraint(name, "orders", schema="book", type_="check")
