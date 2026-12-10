"""Base entity for Parkster."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import ParksterCoordinator


class ParksterEntity(CoordinatorEntity[ParksterCoordinator]):
    """One device per Parkster account."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ParksterCoordinator, key: str) -> None:
        super().__init__(coordinator)
        account_id = coordinator.config_entry.unique_id
        self._attr_unique_id = f"{account_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(account_id))},
            name="Parkster",
            manufacturer="Parkster",
            entry_type=DeviceEntryType.SERVICE,
        )
