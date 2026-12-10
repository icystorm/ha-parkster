"""Diagnostics for Parkster."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .coordinator import ParksterConfigEntry

TO_REDACT = {
    CONF_EMAIL,
    CONF_USERNAME,
    CONF_PASSWORD,
    "licenseNbr",
    "phoneNumber",
    "firstName",
    "lastName",
    "ssn",
    "personalNumber",
    "address",
    "humanReadableIdentifier",
}


def _strip_favorite_names(account: dict[str, Any]) -> dict[str, Any]:
    """Favourites carry nicknames the user chose, often people's names."""
    favorites = [
        {**fav, "name": "**REDACTED**"} if fav.get("name") else fav
        for fav in account.get("favorites") or []
    ]
    return {**account, "favorites": favorites} if favorites else account


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ParksterConfigEntry
) -> dict[str, Any]:
    """Return the raw account response with personal data removed."""
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
        "account": async_redact_data(
            _strip_favorite_names(entry.runtime_data.data.account), TO_REDACT
        ),
    }
