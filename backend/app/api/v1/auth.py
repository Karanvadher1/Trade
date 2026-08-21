from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings, resolve_frontend_url, resolve_upstox_redirect_uri
from app.container import create_services
from app.dependencies.upstox_token import ensure_upstox_token
from app.infrastructure.database.repositories.user_repository import UserRepository
from app.infrastructure.database.session import async_session_factory, get_db_session
from app.infrastructure.upstox.auth import UpstoxAuthService

router = APIRouter(prefix="/auth", tags=["auth"])


class ManualTokenRequest(BaseModel):
    access_token: str
    refresh_token: str = ""
    email: str | None = None


def _auth_payload(
    *,
    authenticated: bool,
    source: str | None,
    email: str | None = None,
    expires_at: datetime | None = None,
    expired: bool = False,
) -> dict:
    from app.services.trading_mode import is_paper_trading

    paper = is_paper_trading()
    from app.infrastructure.upstox.errors import STATIC_IP_MESSAGE, is_api_ip_blocked

    ip_blocked = is_api_ip_blocked() and not paper
    payload = {
        "authenticated": authenticated,
        "source": source,
        "email": email,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "expired": expired,
        "sandbox": paper,
        "paper_trading": paper,
        "login_url": "/api/v1/auth/upstox",
        "api_access_blocked": ip_blocked,
        "api_access_message": STATIC_IP_MESSAGE if ip_blocked else None,
    }
    return payload


@router.get("/config")
async def auth_config():
    """OAuth values to register in the Upstox Developer Apps portal."""
    settings = get_settings()
    return {
        "client_id": settings.upstox_api_key,
        "redirect_uri": resolve_upstox_redirect_uri(settings),
        "redirect_uri_hint": (
            "Add this exact Redirect URI in your Upstox app settings "
            "(Apps → your app → Redirect URI). Must match character-for-character."
        ),
        "portal_url": "https://account.upstox.com/developer/apps",
        "static_ip_hint": (
            "If you see UDAPI1154, add this server's public IP under Static IP in your Upstox app "
            "(Developer Apps → your app → Static IP). Use Paper mode until whitelisted."
        ),
    }


@router.get("/upstox")
async def upstox_login():
    """Redirect user to Upstox OAuth authorization page."""
    services = create_services()
    auth: UpstoxAuthService = services["upstox_auth"]
    url = auth.get_authorization_url()
    return RedirectResponse(url=url)


@router.get("/upstox/callback")
async def upstox_callback(
    code: str = Query(..., description="Authorization code from Upstox"),
    session: AsyncSession = Depends(get_db_session),
):
    """Exchange OAuth code for tokens and persist encrypted credentials in DB."""
    settings = get_settings()
    services = create_services()
    auth: UpstoxAuthService = services["upstox_auth"]

    try:
        token_response = await auth.exchange_code_for_token(code)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Token exchange failed: {e}")

    from app.services.token_service import TokenService

    token_service = TokenService(auth, services["upstox_client"], session)
    await token_service.save_oauth_tokens(token_response)

    from app.app_state import get_app_state

    state = get_app_state()
    if state:
        state.token_service = token_service
        await state.restart_market_monitor()

    frontend = resolve_frontend_url(settings)
    return RedirectResponse(url=f"{frontend}/login?auth=success")


@router.get("/status")
async def auth_status(
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
):
    """Check Upstox authentication status (DB tokens preferred)."""
    settings = get_settings()
    services = create_services()

    repo = UserRepository(session)
    user = await repo.get_active_with_token()
    if user and user.access_token_encrypted:
        expires = user.token_expires_at
        is_expired = expires < datetime.now(timezone.utc) if expires else False
        return _auth_payload(
            authenticated=not is_expired and bool(services["upstox_client"]._access_token),
            source="database",
            email=user.email,
            expires_at=expires,
            expired=is_expired,
        )

    if settings.upstox_access_token and services["upstox_client"]._access_token:
        return _auth_payload(
            authenticated=True,
            source="environment",
            email=settings.default_user_email,
        )

    return _auth_payload(authenticated=False, source=None)


@router.post("/token")
async def save_manual_token(
    body: ManualTokenRequest,
    session: AsyncSession = Depends(get_db_session),
):
    """
    Save access token from Upstox Developer portal (Generate Token button).
    Same end result as OAuth — token stored encrypted in DB.
    """
    from app.app_state import get_app_state
    from app.services.token_service import TokenService

    settings = get_settings()
    services = create_services()
    auth: UpstoxAuthService = services["upstox_auth"]
    token_service = TokenService(auth, services["upstox_client"], session)

    email = body.email or settings.default_user_email
    expires_at = datetime.now(timezone.utc) + timedelta(hours=24)
    repo = UserRepository(session)
    await repo.upsert_user_tokens(
        email=email,
        access_token_encrypted=auth.encrypt_token(body.access_token.strip()),
        refresh_token_encrypted=auth.encrypt_token(body.refresh_token.strip())
        if body.refresh_token
        else "",
        token_expires_at=expires_at,
    )
    await session.commit()

    services["upstox_client"].set_access_token(body.access_token.strip())
    token_service._access_token = body.access_token.strip()

    state = get_app_state()
    if state:
        state.token_service = token_service
        await state.restart_market_monitor()

    return {"ok": True, "message": "Token saved to database", "email": email}


@router.post("/logout")
async def logout(session: AsyncSession = Depends(get_db_session)):
    """Clear stored Upstox tokens and stop live market feeds."""
    from app.app_state import get_app_state
    from app.services.token_service import TokenService

    services = create_services()
    token_service = TokenService(services["upstox_auth"], services["upstox_client"], session)
    await token_service.clear_stored_tokens(session)

    state = get_app_state()
    if state:
        state.token_service = token_service
        await state.stop_market_monitor()

    return {"ok": True, "message": "Logged out — tokens removed from database"}
