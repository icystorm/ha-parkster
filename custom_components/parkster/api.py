"""Minimal async client for the unofficial Parkster mobile API."""

from __future__ import annotations

import base64
import time
from typing import Any

import aiohttp

from .const import BASE_URL, DEFAULT_APP_VERSION, LOCALE, PLATFORM, PLATFORM_VERSION


class ParksterError(Exception):
    """Generic Parkster API error."""


class ParksterAuthError(ParksterError):
    """Credentials were rejected."""


class ParksterClient:
    """Talks to api.parkster.se with HTTP Basic auth on every request."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        email: str,
        password: str,
        app_version: str = DEFAULT_APP_VERSION,
    ) -> None:
        self._session = session
        token = base64.b64encode(f"{email}:{password}".encode()).decode()
        self._headers = {"Accept": "application/json", "Authorization": f"Basic {token}"}
        self._app_version = app_version

    def _device_params(self) -> dict[str, str]:
        return {
            "platform": PLATFORM,
            "platformVersion": PLATFORM_VERSION,
            "version": self._app_version,
            "locale": LOCALE,
            "clientTime": str(int(time.time() * 1000)),
        }

    async def _request(
        self, method: str, path: str, data: dict[str, str] | None = None
    ) -> Any:
        params = None
        form = None
        if method == "GET":
            params = {**self._device_params(), **(data or {})}
        else:
            form = {**(data or {}), **self._device_params()}
        try:
            async with self._session.request(
                method,
                f"{BASE_URL}{path}",
                params=params,
                data=form,
                headers=self._headers,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                if resp.status in (401, 403):
                    raise ParksterAuthError(f"Authentication failed ({resp.status})")
                if resp.status != 200:
                    raise ParksterError(await _error_message(resp))
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ParksterError(f"Cannot reach Parkster: {err}") from err

    async def login(self) -> dict[str, Any]:
        """Return the account object: cars, payment accounts and parkings."""
        return await self._request("GET", "/people/login")


async def _error_message(resp: aiohttp.ClientResponse) -> str:
    try:
        body = await resp.json(content_type=None)
        message = body["data"]["displayMessage"]
        if message:
            return str(message)
    except (ValueError, KeyError, TypeError, aiohttp.ContentTypeError):
        pass
    return f"Parkster request failed (status {resp.status})"
