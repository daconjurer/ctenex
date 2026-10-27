"""nullable order price

Market orders carry no price.

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-26 21:40:00

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TABLES = (("orders", "book"), ("historic_orders", "history"))


def upgrade() -> None:
    for table, schema in TABLES:
        op.alter_column(
            table,
            "price",
            existing_type=sa.DECIMAL(precision=5, scale=2),
            nullable=True,
            schema=schema,
        )


def downgrade() -> None:
    # Fails while market orders (NULL price) exist, rather than silently deleting them.
    for table, schema in TABLES:
        op.alter_column(
            table,
            "price",
            existing_type=sa.DECIMAL(precision=5, scale=2),
            nullable=False,
            schema=schema,
        )
