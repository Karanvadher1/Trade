import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.api.websocket import alerts_ws, market_ws
from app.app_state import AppState, set_app_state
from app.config import get_settings
from app.scheduler.jobs import create_scheduler
from app.startup import initialize_app

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    scheduler = create_scheduler()
    scheduler.start()

    state = AppState()
    set_app_state(state)
    app.state.app_state = state

    try:
        await initialize_app(state)
    except Exception as e:
        logger.error("Failed to initialize market services: %s", e)
        logger.info("API will run without market monitor — fix DB connection or auth")

    logger.info("%s started", settings.app_name)
    yield

    await state.stop_market_monitor()
    scheduler.shutdown(wait=False)
    logger.info("Application shutdown complete")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_router)
    app.include_router(market_ws.router)
    app.include_router(alerts_ws.router)

    # Upstox OAuth callback — path must match Redirect URI in Developer Apps portal
    from app.api.v1.auth import upstox_callback

    app.add_api_route("/upstox/callback", upstox_callback, methods=["GET"])

    return app


app = create_app()
