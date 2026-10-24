import asyncio

from ctenex.core.db.async_session import (
    DatabaseManager,
    create_custom_engine,
    get_async_session,
)
from ctenex.domain.contracts import build_contracts
from ctenex.domain.entities import Country
from ctenex.settings.application import get_app_settings


async def init_db():
    db_settings = get_app_settings().db
    engine = create_custom_engine(str(db_settings.uri))

    await DatabaseManager.drop_db(engine=engine)
    await DatabaseManager.setup_db(engine=engine)

    async with get_async_session() as session:
        session.add(
            Country(
                country_id="GB",
                name="United Kingdom",
            )
        )
        await session.commit()

    async with get_async_session() as session:
        session.add_all(build_contracts())
        await session.commit()


if __name__ == "__main__":
    asyncio.run(init_db())
