import argparse
import asyncio

from sqlalchemy import select

from ctenex.core.db.async_session import (
    DatabaseManager,
    create_custom_engine,
    get_async_session,
)
from ctenex.domain.contracts import build_contracts
from ctenex.domain.entities import Contract, Country
from ctenex.settings.application import get_app_settings


async def init_db(reset: bool = False):
    """Create the schema and seed reference data.

    Safe to run on every start: tables are only created if missing and rows are
    only inserted if absent (existing rows are never updated). Pass `reset` to
    drop everything first.
    """
    db_settings = get_app_settings().db
    engine = create_custom_engine(str(db_settings.uri))

    if reset:
        await DatabaseManager.drop_db(engine=engine)
    await DatabaseManager.setup_db(engine=engine)

    async with get_async_session() as session:
        existing = await session.scalars(select(Country.country_id))
        if "GB" not in existing.all():
            session.add(Country(country_id="GB", name="United Kingdom"))
        await session.commit()

    async with get_async_session() as session:
        existing = await session.scalars(select(Contract.contract_id))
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
