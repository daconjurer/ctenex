import argparse
import asyncio
from pathlib import Path

from sqlalchemy import select

from alembic import command
from alembic.config import Config
from ctenex.core.db.async_session import (
    DatabaseManager,
    create_custom_engine,
    get_async_session,
)
from ctenex.domain.persistence.seed import build_contracts, build_countries
from ctenex.domain.persistence.tables import ContractRow, Country
from ctenex.settings.application import get_app_settings


def alembic_config() -> Config:
    return Config(str(Path(__file__).parents[1] / "alembic.ini"))


async def init_db(reset: bool = False):
    """Migrate the schema to the latest revision and seed reference data.

    Safe to run on every start: migrations apply only once and rows are only
    inserted if absent (existing rows are never updated). Pass `reset` to drop
    everything first.
    """
    db_settings = get_app_settings().db
    engine = create_custom_engine(str(db_settings.uri))

    if reset:
        await DatabaseManager.drop_db(engine=engine)
    # Alembic runs its own event loop, so it goes to a thread
    await asyncio.to_thread(command.upgrade, alembic_config(), "head")

    async with get_async_session() as session:
        existing = set((await session.scalars(select(Country.country_id))).all())
        session.add_all(c for c in build_countries() if c.country_id not in existing)
        await session.commit()

    async with get_async_session() as session:
        existing = await session.scalars(select(ContractRow.contract_id))
        existing_ids = set(existing.all())
        session.add_all(
            c for c in build_contracts() if c.contract_id not in existing_ids
        )
        await session.commit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=init_db.__doc__)
    parser.add_argument(
        "--reset",
        action="store_true",
        help="drop all tables before creating and seeding them (destroys data)",
    )
    asyncio.run(init_db(reset=parser.parse_args().reset))
