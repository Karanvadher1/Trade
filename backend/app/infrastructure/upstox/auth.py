import base64
import hashlib
import logging
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings, resolve_upstox_redirect_uri
from app.infrastructure.upstox.client import UpstoxClient

logger = logging.getLogger(__name__)


def _derive_fernet_key(secret: str) -> bytes:
    if len(secret) == 44:
        try:
            return secret.encode()
        except Exception:
            pass
    digest = hashlib.sha256(secret.encode()).digest()
    return base64.urlsafe_b64encode(digest)


class UpstoxAuthService:
    def __init__(self, client: UpstoxClient | None = None) -> None:
        self._settings = get_settings()
        self._client = client or UpstoxClient()
        self._fernet = Fernet(_derive_fernet_key(self._settings.encryption_key))

    def encrypt_token(self, token: str) -> str:
        return self._fernet.encrypt(token.encode()).decode()

    def decrypt_token(self, encrypted: str) -> str:
        if not encrypted:
            return ""
        try:
            return self._fernet.decrypt(encrypted.encode()).decode()
        except InvalidToken as e:
            logger.error("Token decryption failed — check ENCRYPTION_KEY matches the key used to encrypt")
            raise e

    def get_authorization_url(self) -> str:
        redirect_uri = quote(resolve_upstox_redirect_uri(self._settings), safe="")
        client_id = quote(self._settings.upstox_api_key, safe="")
        return (
            f"https://api.upstox.com/v2/login/authorization/dialog"
            f"?response_type=code"
            f"&client_id={client_id}"
            f"&redirect_uri={redirect_uri}"
        )

    async def exchange_code_for_token(self, code: str) -> dict:
        return await self._client.post_form(
            "/login/authorization/token",
            data={
                "code": code,
                "client_id": self._settings.upstox_api_key,
                "client_secret": self._settings.upstox_api_secret,
                "redirect_uri": resolve_upstox_redirect_uri(self._settings),
                "grant_type": "authorization_code",
            },
        )

    async def refresh_access_token(self, refresh_token: str) -> dict:
        return await self._client.post_form(
            "/login/authorization/token",
            data={
                "client_id": self._settings.upstox_api_key,
                "client_secret": self._settings.upstox_api_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
