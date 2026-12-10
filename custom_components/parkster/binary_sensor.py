"""Binary sensor for Parkster."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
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
    async_add_entities([ParksterParkingActive(entry.runtime_data, "parking_active")])


class ParksterParkingActive(ParksterEntity, BinarySensorEntity):
    """On while a short-term parking is running."""

    _attr_translation_key = "parking_active"

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data.short_term)
