"""Polling coordinator for Parkster."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import ParksterAuthError, ParksterClient, ParksterError
from .const import (
    CONF_EXTEND_MINUTES,
    DEFAULT_EXTEND_MINUTES,
    DOMAIN,
    END_GRACE,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

type ParksterConfigEntry = ConfigEntry[ParksterCoordinator]


def ms_to_datetime(value: Any) -> datetime | None:
    """Parkster sends timestamps as Unix milliseconds."""
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    return datetime.fromtimestamp(value / 1000, tz=UTC)


@dataclass
class ParksterData:
    """Parsed account state."""

    account: dict[str, Any]
    short_term: list[dict[str, Any]] = field(default_factory=list)
    long_term: list[dict[str, Any]] = field(default_factory=list)

    @property
    def current(self) -> dict[str, Any] | None:
        """The active short-term parking that ends first."""
        if not self.short_term:
            return None
        return min(self.short_term, key=lambda p: p.get("timeoutTime") or 0)


def booked_minutes(parking: dict[str, Any]) -> int:
    """Booked duration of a parking in minutes, from check-in to planned end."""
    return round((parking["timeoutTime"] - parking["checkInTime"]) / 60000)


def extension_room(parking: dict[str, Any]) -> int | None:
    """Minutes the parking can still be extended by; None = no known limit."""
    if parking.get("changeTimeoutProhibited") or parking.get("modificationProhibited"):
        return 0
    zone = parking.get("parkingZone") or {}
    limit = zone.get("maxTimeoutMinutes") or (zone.get("feeZone") or {}).get(
        "maxTimeoutMinutes"
    )
    if not limit:
        return None
    return max(0, int(limit) - booked_minutes(parking))


class ParksterCoordinator(DataUpdateCoordinator[ParksterData]):
    """Fetches /people/login as rarely as possible."""

    config_entry: ParksterConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ParksterConfigEntry,
        client: ParksterClient,
        idle_interval: timedelta,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=idle_interval,
        )
        self.client = client
        self.idle_interval = idle_interval
        self.zone_cache: dict[int, dict[str, Any]] = {}

    async def _async_update_data(self) -> ParksterData:
        try:
            account = await self.client.login()
        except ParksterAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except ParksterError as err:
            raise UpdateFailed(str(err)) from err

        data = ParksterData(
            account=account,
            short_term=list(account.get("shortTermParkings") or []),
            long_term=list(account.get("longTermParkings") or []),
        )
        self._schedule_next(data)
        return data

    def _schedule_next(self, data: ParksterData) -> None:
        """Poll right after the current parking ends, otherwise at the idle rate."""
        interval = self.idle_interval
        if data.current and (end := ms_to_datetime(data.current.get("timeoutTime"))):
            until_end = end + END_GRACE - dt_util.utcnow()
            interval = max(MIN_SCAN_INTERVAL, min(interval, until_end))
        self.update_interval = interval

    def apply_parking(self, parking: dict[str, Any], *, ended: bool = False) -> None:
        """Merge a parking returned by an action, saving a poll."""
        data = self.data
        others = [p for p in data.short_term if p.get("id") != parking.get("id")]
        short_term = others if ended else [*others, parking]
        new = ParksterData(
            account={**data.account, "shortTermParkings": short_term},
            short_term=short_term,
            long_term=data.long_term,
        )
        self._schedule_next(new)
        self.async_set_updated_data(new)

    @property
    def extend_minutes(self) -> int:
        """Minutes to add when no duration is given."""
        return int(
            self.config_entry.options.get(CONF_EXTEND_MINUTES, DEFAULT_EXTEND_MINUTES)
        )

    async def async_extend(self, parking_id: int, minutes: int) -> dict[str, Any]:
        """Extend a parking and update the entities from the answer."""
        current = next(
            (p for p in self.data.short_term if p.get("id") == parking_id), None
        )
        if current is None:
            raise ParksterError(f"No running parking {parking_id}")
        room = extension_room(current)
        if room is not None and room <= 0:
            raise ParksterError("This parking cannot be extended further")
        add = minutes if room is None else min(minutes, room)
        # The API takes the new total duration since check-in, not the minutes
        # to add (confirmed live: offset 15 on a 50-minute parking cut it to 15).
        parking = await self.client.extend_parking(
            parking_id, booked_minutes(current) + add
        )
        # The answer lacks id, zone and car; keep them from the known parking.
        parking = {**current, **parking, "id": parking_id}
        self.apply_parking(parking)
        return parking

    async def async_stop(self, parking_id: int) -> dict[str, Any]:
        """Stop a parking and update the entities from the answer."""
        parking = await self.client.stop_parking(parking_id)
        self.apply_parking({**parking, "id": parking_id}, ended=True)
        return parking
