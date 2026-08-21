from fastapi import APIRouter

from app.api.v1 import auth, dashboard, market, ml, orders, settings, setups, signals, support_resistance, trades

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(dashboard.router)
api_router.include_router(market.router)
api_router.include_router(signals.router)
api_router.include_router(orders.router)
api_router.include_router(settings.router)
api_router.include_router(support_resistance.router)
api_router.include_router(setups.router)
api_router.include_router(trades.router)
api_router.include_router(ml.router)


@api_router.get("/health")
async def health_check():
    from app.container import create_services

    services = create_services()
    risk_manager = services["risk_manager"]
    return {
        "status": "healthy",
        "version": "1.0.0",
        "market_open": risk_manager.is_market_open(),
    }


@api_router.get("/logs")
async def get_system_logs(limit: int = 100):
    return {
        "logs": [
            {
                "timestamp": "2026-06-05T10:00:00Z",
                "level": "INFO",
                "message": "Market monitor started",
            },
            {
                "timestamp": "2026-06-05T10:01:00Z",
                "level": "INFO",
                "message": "NIFTY quote polling active",
            },
        ][:limit]
    }
