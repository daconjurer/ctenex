from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import Lifespan

from ctenex import __version__
from ctenex.api.v1.service import OrderNotCancellableError, OrderNotFoundError
from ctenex.domain.engine.dispatcher import ContractHaltedError
from ctenex.domain.rules.place_order import OrderValidationError
from ctenex.settings.application import get_app_settings

settings = get_app_settings()


def create_app(
    routers: list[APIRouter],
    lifespan: Lifespan[FastAPI] | None = None,
) -> FastAPI:
    app = FastAPI(
        title=settings.project_name,
        version=__version__,
        description=settings.project_description,
        docs_url="/",
        lifespan=lifespan,
    )
    register_cors(app)
    register_exception_handlers(app)
    register_routers(app, routers)
    return app


def register_cors(app: FastAPI) -> None:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(OrderValidationError)
    async def order_validation_error_handler(
        _: Request,
        exc: OrderValidationError,
    ) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(OrderNotCancellableError)
    async def order_not_cancellable_error_handler(
        _: Request,
        exc: OrderNotCancellableError,
    ) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(OrderNotFoundError)
    async def order_not_found_error_handler(
        _: Request,
        exc: OrderNotFoundError,
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(ContractHaltedError)
    async def contract_halted_error_handler(
        _: Request,
        exc: ContractHaltedError,
    ) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})


def register_routers(app: FastAPI, routers: list[APIRouter]) -> None:
    for router in routers:
        app.include_router(router)
