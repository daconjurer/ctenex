"""contract units

A contract's quantity is in a unit and its price in a currency. Both are reference
tables, like countries, and the contracts point at them.

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-27 22:30:00

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# What the backfill points existing contracts at
UNITS = [("MW", "Megawatt")]
CURRENCIES = [("GBP", "Pound sterling"), ("EUR", "Euro")]
CURRENCY_BY_LOCATION = {"GB": "GBP", "DE": "EUR"}


def create_reference_table(table: str, key: str) -> None:
    op.create_table(
        table,
        sa.Column(key, sa.String(), nullable=False),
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
        sa.UniqueConstraint(key),
        schema="metadata",
    )


def insert_rows(table: str, key: str, rows: list[tuple[str, str]]) -> None:
    op.get_bind().execute(
        sa.text(
            f"INSERT INTO metadata.{table} (id, {key}, name, is_deleted, is_active) "
            "VALUES (gen_random_uuid(), :code, :name, false, true)"
        ),
        [{"code": code, "name": name} for code, name in rows],
    )


def upgrade() -> None:
    """Upgrade schema."""
    create_reference_table("units", "unit_id")
    create_reference_table("currencies", "currency_id")
    insert_rows("units", "unit_id", UNITS)
    insert_rows("currencies", "currency_id", CURRENCIES)

    op.add_column(
        "contracts", sa.Column("quantity_unit", sa.String()), schema="metadata"
    )
    op.add_column("contracts", sa.Column("currency", sa.String()), schema="metadata")
    op.execute("UPDATE metadata.contracts SET quantity_unit = 'MW'")
    for location, currency in CURRENCY_BY_LOCATION.items():
        op.get_bind().execute(
            sa.text(
                "UPDATE metadata.contracts SET currency = :currency "
                "WHERE location = :location"
            ),
            {"currency": currency, "location": location},
        )
    # A contract in a location with no known currency leaves NULL here, so this
    # fails loudly instead of guessing
    op.alter_column("contracts", "quantity_unit", nullable=False, schema="metadata")
    op.alter_column("contracts", "currency", nullable=False, schema="metadata")
    for column, table, target in (
        ("quantity_unit", "units", "unit_id"),
        ("currency", "currencies", "currency_id"),
    ):
        op.create_foreign_key(
            None,
            "contracts",
            table,
            [column],
            [target],
            source_schema="metadata",
            referent_schema="metadata",
        )


def downgrade() -> None:
    """Downgrade schema."""
    # Dropping a column drops the foreign key on it
    op.drop_column("contracts", "currency", schema="metadata")
    op.drop_column("contracts", "quantity_unit", schema="metadata")
    op.drop_table("currencies", schema="metadata")
    op.drop_table("units", schema="metadata")
