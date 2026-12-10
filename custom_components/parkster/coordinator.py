"""Polling coordinator for Parkster."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import ParksterAuthError, ParksterClient, ParksterError
from .const import DOMAIN, SCAN_INTERVAL_IDLE, SCAN_INTERVAL_PARKING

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


class ParksterCoordinator(DataUpdateCoordinator[ParksterData]):
    """Fetches /people/login; polls faster while a parking is running."""

    config_entry: ParksterConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ParksterConfigEntry, client: ParksterClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL_IDLE,
        )
        self.client = client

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
        self.update_interval = (
            SCAN_INTERVAL_PARKING if data.short_term else SCAN_INTERVAL_IDLE
        )
        return data
