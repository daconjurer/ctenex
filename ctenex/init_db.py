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
from ctenex.domain.persistence.seed import (
    build_contracts,
    build_countries,
    build_currencies,
    build_units,
)
from ctenex.domain.persistence.tables import ContractRow, Country, Currency, Unit
from ctenex.settings.application import get_app_settings


def alembic_config() -> Config:
    return Config(str(Path(__file__).parents[1] / "alembic.ini"))


async def init_db(reset: bool = False):
    """Migrate the schema to the latest revision and seed reference data.

    Safe to run on every start: migrations apply only once and rows are only
    inserted if absent (existing rows are never updated). Pass `reset` to drop
    everything first.
    """
    if reset:
        engine = create_custom_engine(str(get_app_settings().db.uri))
        await DatabaseManager.drop_db(engine=engine)
        await engine.dispose()
    # Alembic runs its own event loop, so it goes to a thread
    await asyncio.to_thread(command.upgrade, alembic_config(), "head")

    # Reference rows come first: contracts point at them
    await seed(Country, "country_id", build_countries())
    await seed(Unit, "unit_id", build_units())
    await seed(Currency, "currency_id", build_currencies())
    await seed(ContractRow, "contract_id", build_contracts())


async def seed(model, key: str, rows) -> None:
    """Insert the rows whose `key` is not stored yet; stored rows are never updated."""
    async with get_async_session() as session:
        existing = set((await session.scalars(select(getattr(model, key)))).all())
        session.add_all(r for r in rows if getattr(r, key) not in existing)
        await session.commit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=init_db.__doc__)
    parser.add_argument(
        "--reset",
        action="store_true",
        help="drop all tables before creating and seeding them (destroys data)",
    )
    asyncio.run(init_db(reset=parser.parse_args().reset))
