import logging
from typing import Any

import httpx

from app.config import get_settings
from app.core.exceptions import UpstoxAPIError
from app.infrastructure.upstox.rate_limit import (
    is_rate_limited,
    mark_rate_limited,
    note_successful_request,
    seconds_until_retry,
)

logger = logging.getLogger(__name__)


class UpstoxClient:
    def __init__(self, access_token: str | None = None) -> None:
        self._settings = get_settings()
        self._access_token = access_token
        self._client = httpx.AsyncClient(
            base_url=self._settings.upstox_base_url,
            timeout=httpx.Timeout(12.0, connect=5.0),
        )

    def set_access_token(self, token: str | None) -> None:
        self._access_token = token or None

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        return headers

    def _reject_if_rate_limited(self) -> None:
        if is_rate_limited():
            raise UpstoxAPIError(
                f"Upstox rate limit active — retry in {seconds_until_retry()}s",
                status_code=429,
            )

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        self._reject_if_rate_limited()
        try:
            response = await self._client.request(
                method,
                path,
                headers=self._headers(),
                **kwargs,
            )
        except httpx.TimeoutException as exc:
            mark_rate_limited(45)
            raise UpstoxAPIError(f"Upstox request timed out: {exc}", status_code=504) from exc
        return self._handle_response(response)

    async def get(self, path: str, params: dict | None = None) -> Any:
        return await self._request("GET", path, params=params)

    async def post(self, path: str, data: dict | None = None, params: dict | None = None) -> Any:
        return await self._request("POST", path, json=data, params=params)

    async def put(self, path: str, data: dict | None = None) -> Any:
        return await self._request("PUT", path, json=data)

    async def post_form(self, path: str, data: dict | None = None) -> Any:
        headers = {"Accept": "application/json"}
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        response = await self._client.post(path, headers=headers, data=data)
        return self._handle_response(response)

    async def get_redirect_url(self, url: str) -> str:
        self._reject_if_rate_limited()
        headers = {"Accept": "*/*"}
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        response = await self._client.get(url, headers=headers, follow_redirects=False)
        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("location")
            if location:
                return location
        raise UpstoxAPIError(f"Expected redirect from {url}, got {response.status_code}")

    async def delete(self, path: str) -> Any:
        return await self._request("DELETE", path)

    def _handle_response(self, response: httpx.Response) -> Any:
        if response.status_code >= 400:
            if response.status_code == 429:
                mark_rate_limited()
            from app.infrastructure.upstox.errors import inspect_upstox_error

            inspect_upstox_error(response.status_code, response.text)
            log = logger.warning if response.status_code in (401, 403, 429) else logger.error
            log("Upstox API error: %s %s", response.status_code, response.text)
            raise UpstoxAPIError(
                f"Upstox API error {response.status_code}: {response.text}",
                status_code=response.status_code,
            )
        note_successful_request()
        from app.infrastructure.upstox.errors import clear_static_ip_block

        clear_static_ip_block()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()
