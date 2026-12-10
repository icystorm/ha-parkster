"""Buttons to stop or extend the running parking."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import ParksterError
from .coordinator import ParksterConfigEntry, ParksterCoordinator
from .entity import ParksterEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ParksterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            ParksterStopButton(coordinator, "stop_parking"),
            ParksterExtendButton(coordinator, "extend_parking"),
        ]
    )


class _ParkingButton(ParksterEntity, ButtonEntity):
    """Acts on the parking that ends first; unavailable while none runs."""

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.current is not None

    def _parking_id(self) -> int:
        current = self.coordinator.data.current
        if current is None:
            raise HomeAssistantError("No parking is running")
        return current["id"]


class ParksterStopButton(_ParkingButton):
    """Ends the running parking."""

    _attr_translation_key = "stop_parking"

    async def async_press(self) -> None:
        try:
            await self.coordinator.async_stop(self._parking_id())
        except ParksterError as err:
            raise HomeAssistantError(f"Could not stop parking: {err}") from err


class ParksterExtendButton(_ParkingButton):
    """Adds the minutes set in the options to the running parking."""

    _attr_translation_key = "extend_parking"

    def __init__(self, coordinator: ParksterCoordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._attr_extra_state_attributes: dict[str, Any] = {
            "extend_minutes": coordinator.extend_minutes
        }

    async def async_press(self) -> None:
        try:
            await self.coordinator.async_extend(
                self._parking_id(), self.coordinator.extend_minutes
            )
        except ParksterError as err:
            raise HomeAssistantError(f"Could not extend parking: {err}") from err
