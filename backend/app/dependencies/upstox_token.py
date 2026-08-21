import logging

from fastapi import Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.container import create_services
from app.infrastructure.database.repositories.user_repository import UserRepository
from app.infrastructure.database.session import get_db_session

logger = logging.getLogger(__name__)


async def ensure_upstox_token(session: AsyncSession = Depends(get_db_session)) -> bool:
    """Load Upstox access token from DB (or env fallback) onto the shared API client."""
    services = create_services()
    client = services["upstox_client"]
    if client._access_token:
        return True

    settings = get_settings()
    auth = services["upstox_auth"]
    repo = UserRepository(session)

    user = await repo.get_active_with_token()
    if user and user.access_token_encrypted:
        try:
            token = auth.decrypt_token(user.access_token_encrypted)
            client.set_access_token(token)
            logger.debug("Upstox token bound from database for %s", user.email)
            return True
        except Exception as e:
            logger.error("Failed to decrypt DB token: %s", e)

    if settings.upstox_access_token:
        client.set_access_token(settings.upstox_access_token)
        logger.debug("Upstox token bound from environment")
        return True

    return False


async def require_upstox_token(session: AsyncSession = Depends(get_db_session)) -> bool:
    """Like ensure_upstox_token but raises 401 when no token is available."""
    settings = get_settings()
    from app.services.trading_mode import is_paper_trading

    if is_paper_trading():
        return True

    from app.infrastructure.upstox.errors import STATIC_IP_MESSAGE, is_api_ip_blocked

    if is_api_ip_blocked():
        raise HTTPException(status_code=403, detail=STATIC_IP_MESSAGE)

    if await ensure_upstox_token(session):
        return True

    raise HTTPException(
        status_code=401,
        detail="Connect Upstox before placing orders — open Login and authorize",
    )
