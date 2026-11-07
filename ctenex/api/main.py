import sys

from loguru import logger

from ctenex.api.app_factory import create_app
from ctenex.api.controllers.status import router as status_router
from ctenex.api.v1.controllers.exchange import router as exchange_router
from ctenex.api.v1.lifespan import lifespan
from ctenex.settings.application import get_app_settings

settings = get_app_settings()

# Replace loguru's default handler, which logs everything from DEBUG up
logger.remove()
logger.add(sys.stderr, level=settings.log_level)

# The book lives in memory and every match cycle is journaled to Postgres, so the app
# needs a migrated database to start (compose runs the `migrate` service first).
app = create_app(routers=[status_router, exchange_router], lifespan=lifespan)


def main():
    _reload = settings.environment == "dev"
    logger.info(f"Running in {settings.environment} mode")

    uvicorn.run(
        app="ctenex.api.main:app",
        host=str(settings.api.api_host),
        port=settings.api.api_port,
        reload=_reload,
    )


if __name__ == "__main__":
    import uvicorn

    main()
