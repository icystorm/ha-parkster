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
        username: str,
        password: str,
        app_version: str = DEFAULT_APP_VERSION,
    ) -> None:
        self._session = session
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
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

    async def get_zone(self, zone_id: int) -> dict[str, Any]:
        """Zone details including the fee zone needed to start a parking."""
        return await self._request("GET", f"/parking-zones/{zone_id}")

    async def search_zones_by_location(
        self, lat: float, lon: float, radius: int
    ) -> list[dict[str, Any]]:
        """Zones at and near a position."""
        pos = {"searchLat": f"{lat:.6f}", "searchLong": f"{lon:.6f}"}
        result = await self._request(
            "GET",
            "/parking-zones/location-search",
            {
                **pos,
                "userLat": pos["searchLat"],
                "userLong": pos["searchLong"],
                "radius": str(radius),
            },
        )
        return list(result.get("parkingZonesAtPosition") or []) + list(
            result.get("parkingZonesNearbyPosition") or []
        )

    async def search_zones(self, query: str, user_id: int) -> list[dict[str, Any]]:
        """Free-text zone search."""
        result = await self._request(
            "GET",
            "/parking-zones/search",
            {"query": query, "countryCode": "SE", "userId": str(user_id)},
        )
        return list(result.get("parkingZones") or [])

    async def start_parking(
        self,
        zone_id: int,
        fee_zone_id: int,
        car_id: int,
        payment_account_id: str,
        minutes: int,
    ) -> dict[str, Any]:
        """Start a short-term parking."""
        return await self._request(
            "POST",
            "/parkings/short-term",
            _parking_form(zone_id, fee_zone_id, car_id, payment_account_id, minutes),
        )

    async def extend_parking(self, parking_id: int, total_minutes: int) -> dict[str, Any]:
        """Set the total duration of a running parking, counted from check-in."""
        return await self._request(
            "PUT",
            f"/parkings/short-term/{parking_id}/timeout",
            {"offset": str(total_minutes)},
        )

    async def stop_parking(self, parking_id: int) -> dict[str, Any]:
        """End a running parking."""
        return await self._request(
            "POST", f"/parkings/short-term/{parking_id}/park-out"
        )

    async def estimate_cost(
        self,
        zone_id: int,
        fee_zone_id: int,
        car_id: int,
        payment_account_id: str,
        minutes: int,
    ) -> dict[str, Any]:
        """Probable cost of a parking."""
        return await self._request(
            "GET",
            "/parkings/short-term/probable-cost",
            _parking_form(zone_id, fee_zone_id, car_id, payment_account_id, minutes),
        )


def _parking_form(
    zone_id: int, fee_zone_id: int, car_id: int, payment_account_id: str, minutes: int
) -> dict[str, str]:
    return {
        "parkingZoneId": str(zone_id),
        "feeZoneId": str(fee_zone_id),
        "carId": str(car_id),
        "paymentAccountId": payment_account_id,
        "timeout": str(minutes),
    }


async def _error_message(resp: aiohttp.ClientResponse) -> str:
    try:
        body = await resp.json(content_type=None)
        message = body["data"]["displayMessage"]
        if message:
            return str(message)
    except (ValueError, KeyError, TypeError, aiohttp.ContentTypeError):
        pass
    return f"Parkster request failed (status {resp.status})"
