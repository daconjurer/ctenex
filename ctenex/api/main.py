from contextlib import AsyncExitStack, asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from loguru import logger

from ctenex.api.app_factory import create_app
from ctenex.api.controllers.status import router as status_router
from ctenex.api.v1.controllers.exchange import router as stateless_exchange_router
from ctenex.api.v1.in_memory.controllers.exchange import (
    router as stateful_exchange_router,
)
from ctenex.api.v1.in_memory.lifespan import lifespan as stateful_lifespan
from ctenex.api.v1.lifespan import lifespan as stateless_lifespan
from ctenex.settings.application import get_app_settings

settings = get_app_settings()

host = settings.api.api_host
port = settings.api.api_port
base_url = str(settings.api.base_url)

# Starlette does not run the lifespan of mounted sub-apps, so the root app
# enters them itself.
mounted_apps: list[FastAPI] = []


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator:
    async with AsyncExitStack() as stack:
        for sub_app in mounted_apps:
            await stack.enter_async_context(sub_app.router.lifespan_context(sub_app))
        yield


app = create_app(routers=[], lifespan=lifespan)

stateful_app_path = "/v1/stateful/"
stateful_app = create_app(
    lifespan=stateful_lifespan,
    routers=[status_router, stateful_exchange_router],
)
stateful_app_url = f"{base_url}{stateful_app_path[1:]}"
app.mount(stateful_app_path, stateful_app)
mounted_apps.append(stateful_app)

stateless_app_path = "/v1/stateless/"
stateless_app = create_app(
    lifespan=stateless_lifespan,
    routers=[status_router, stateless_exchange_router],
)
stateless_app_url = f"{base_url}{stateless_app_path[1:]}"

if settings.enable_stateless_api:
    logger.warning(
        "Stateless (Postgres-backed) API is ENABLED. It does not yet validate "
        "orders, prevent self-matches or support cancellation "
        "(planning/technical-correctness-fixes, Phase 4)."
    )
    app.mount(stateless_app_path, stateless_app)
    mounted_apps.append(stateless_app)
else:
    logger.info(
        "Stateless (Postgres-backed) API is disabled "
        "(set ENABLE_STATELESS_API=true to mount it)."
    )


app.openapi_tags = [
    {
        "name": "v1/stateful",
        "externalDocs": {
            "description": "Stateful API",
            "url": stateful_app_url,
        },
    },
    {
        "name": "v1/stateless",
        "externalDocs": {
            "description": "Stateless API",
            "url": stateless_app_url,
        },
    },
]


def main():
    _reload = settings.environment == "dev"
    logger.info(f"Running in {settings.environment} mode")

    uvicorn.run(
        app="ctenex.api.main:app",
        host=str(host),
        port=port,
        reload=_reload,
    )


if __name__ == "__main__":
    import uvicorn

    main()
