"""Binary sensor for Parkster."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ParksterConfigEntry
from .entity import ParksterEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ParksterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensor."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            ParksterParkingActive(coordinator, "parking_active"),
            ParksterAccountBlocked(coordinator, "account_blocked"),
        ]
    )


class ParksterParkingActive(ParksterEntity, BinarySensorEntity):
    """On while a short-term parking is running."""

    _attr_translation_key = "parking_active"

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data.short_term)


class ParksterAccountBlocked(ParksterEntity, BinarySensorEntity):
    """On when Parkster reports the account as blocked."""

    _attr_translation_key = "account_blocked"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data.account.get("blocked"))
