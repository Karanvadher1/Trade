import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.infrastructure.database.repositories.user_repository import UserRepository
from app.infrastructure.upstox.auth import UpstoxAuthService
from app.infrastructure.upstox.client import UpstoxClient

logger = logging.getLogger(__name__)


class TokenService:
    def __init__(
        self,
        auth_service: UpstoxAuthService,
        client: UpstoxClient,
        session: AsyncSession | None = None,
    ) -> None:
        self._settings = get_settings()
        self._auth = auth_service
        self._client = client
        self._session = session
        self._access_token: str | None = None
        self._user_email = self._settings.default_user_email

    @property
    def access_token(self) -> str | None:
        return self._access_token

    @property
    def is_authenticated(self) -> bool:
        return bool(self._access_token)

    async def initialize(self, session: AsyncSession) -> bool:
        """Load token from database first, then optional env fallback."""
        self._session = session

        repo = UserRepository(session)
        user = await repo.get_active_with_token()
        if user and user.access_token_encrypted:
            try:
                self._access_token = self._auth.decrypt_token(user.access_token_encrypted)
                self._client.set_access_token(self._access_token)
                self._user_email = user.email
                logger.info("Upstox access token loaded from database for %s", user.email)
                if user.token_expires_at and user.token_expires_at < datetime.now(timezone.utc):
                    logger.info("Stored Upstox token expired — attempting refresh")
                    if await self.refresh_token_if_needed():
                        return True
                    await self.clear_stored_tokens(session)
                else:
                    return True
            except Exception as e:
                logger.error("Failed to decrypt stored token: %s", e)

        if self._settings.upstox_access_token:
            self._access_token = self._settings.upstox_access_token
            self._client.set_access_token(self._access_token)
            logger.info("Upstox access token loaded from environment")
            await self._persist_env_tokens(session)
            return True

        logger.warning("No Upstox token — connect via Login page (/login)")
        return False

    async def clear_stored_tokens(self, session: AsyncSession) -> None:
        """Remove tokens from DB and clear in-memory client token."""
        self._session = session
        repo = UserRepository(session)
        user = await repo.get_active_with_token()
        if user:
            await repo.clear_user_tokens(user)
            await session.commit()
        self._access_token = None
        self._client.set_access_token(None)
        logger.info("Upstox tokens cleared from database")

    async def _persist_env_tokens(self, session: AsyncSession) -> None:
        if not self._settings.upstox_access_token:
            return
        repo = UserRepository(session)
        expires_at = datetime.now(timezone.utc) + timedelta(hours=24)
        await repo.upsert_user_tokens(
            email=self._user_email,
            access_token_encrypted=self._auth.encrypt_token(self._settings.upstox_access_token),
            refresh_token_encrypted=self._auth.encrypt_token(
                self._settings.upstox_refresh_token or ""
            ),
            token_expires_at=expires_at,
        )
        await session.commit()

    async def save_oauth_tokens(self, token_response: dict, email: str | None = None) -> None:
        if not self._session:
            raise RuntimeError("TokenService session not initialized")

        data = token_response.get("data", token_response)
        access_token = data.get("access_token")
        refresh_token = data.get("refresh_token", "")
        expires_in = int(data.get("expires_in", 86400))

        if not access_token:
            raise ValueError(f"No access_token in response: {token_response}")

        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
        email = email or self._user_email

        repo = UserRepository(self._session)
        await repo.upsert_user_tokens(
            email=email,
            access_token_encrypted=self._auth.encrypt_token(access_token),
            refresh_token_encrypted=self._auth.encrypt_token(refresh_token) if refresh_token else "",
            token_expires_at=expires_at,
            upstox_user_id=str(data.get("user_id", "")),
        )
        await self._session.commit()

        self._access_token = access_token
        self._client.set_access_token(access_token)
        self._user_email = email
        logger.info("Upstox tokens saved for %s", email)

    async def recover_from_unauthorized(self) -> bool:
        """After a 401, try refresh; clear stored tokens if refresh fails."""
        if not self._session:
            return False

        logger.warning("Upstox token rejected (401) — attempting refresh")
        if await self.refresh_token_if_needed():
            return True

        logger.error("Token refresh failed — clearing stored credentials; re-login required")
        await self.clear_stored_tokens(self._session)
        return False

    async def refresh_token_if_needed(self) -> bool:
        if not self._session:
            return False

        repo = UserRepository(self._session)
        user = await repo.get_active_with_token()
        if not user or not user.refresh_token_encrypted:
            if self._settings.upstox_refresh_token:
                refresh_token = self._settings.upstox_refresh_token
            else:
                return False
        else:
            try:
                refresh_token = self._auth.decrypt_token(user.refresh_token_encrypted)
            except Exception:
                return False

        if not refresh_token:
            return False

        email = user.email if user else self._user_email
        try:
            response = await self._auth.refresh_access_token(refresh_token)
            await self.save_oauth_tokens(response, email)
            logger.info("Upstox access token refreshed")
            return True
        except Exception as e:
            logger.error("Token refresh failed: %s", e)
            return False
