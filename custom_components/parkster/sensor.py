"""Sensors for Parkster."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .coordinator import ParksterConfigEntry, ParksterData, ms_to_datetime
from .entity import ParksterEntity


def _remaining_minutes(data: ParksterData) -> int | None:
    if (p := data.current) is None or (end := ms_to_datetime(p.get("timeoutTime"))) is None:
        return None
    return max(0, int((end - dt_util.utcnow()).total_seconds() // 60))


def _zone(p: dict[str, Any] | None) -> dict[str, Any]:
    return (p or {}).get("parkingZone") or {}


def _city(zone: dict[str, Any]) -> str | None:
    # The account response sends the city as a plain string; other clients
    # see an object with a name.
    city = zone.get("city")
    return city.get("name") if isinstance(city, dict) else city


def _car(p: dict[str, Any] | None) -> dict[str, Any]:
    return (p or {}).get("car") or {}


def _cost(data: ParksterData) -> float | None:
    if (p := data.current) is None:
        return None
    value = p.get("totalCost", p.get("cost"))
    return value if isinstance(value, (int, float)) else None


def _summary(p: dict[str, Any]) -> dict[str, Any]:
    end = ms_to_datetime(p.get("timeoutTime"))
    return {
        "id": p.get("id"),
        "zone": _zone(p).get("name"),
        "zone_code": _zone(p).get("zoneCode"),
        "license_plate": _car(p).get("licenseNbr"),
        "ends": end.isoformat() if end else None,
    }


def _zone_attrs(data: ParksterData) -> dict[str, Any]:
    zone = _zone(data.current)
    return {
        "zone_code": zone.get("zoneCode"),
        "city": _city(zone),
        "latitude": zone.get("latitude"),
        "longitude": zone.get("longitude"),
        "parkings": [_summary(p) for p in data.short_term],
    }


def _cars(data: ParksterData) -> list[dict[str, Any]]:
    return [
        {
            "id": c.get("id"),
            "license_plate": c.get("licenseNbr"),
            "name": (c.get("carPersonalization") or {}).get("name"),
        }
        for c in data.account.get("cars") or []
    ]


def _favorites(account: dict[str, Any]) -> list[dict[str, Any]]:
    """Saved zones; the live API calls them "favorites", older clients "favoriteZones"."""
    result = []
    for fav in account.get("favorites") or []:
        zone = fav.get("parkingZone") or {}
        result.append(
            {
                "zone_id": zone.get("id"),
                "zone_code": zone.get("zoneCode"),
                "zone": zone.get("name"),
                "city": _city(zone),
            }
        )
    for zone in account.get("favoriteZones") or []:
        result.append(
            {
                "zone_id": zone.get("id"),
                "zone_code": zone.get("zoneCode"),
                "zone": zone.get("name"),
                "city": _city(zone),
            }
        )
    return result


@dataclass(frozen=True, kw_only=True)
class ParksterSensorDescription(SensorEntityDescription):
    """Describes a Parkster sensor."""

    value_fn: Callable[[ParksterData], Any]
    attrs_fn: Callable[[ParksterData], dict[str, Any]] | None = None


SENSORS: tuple[ParksterSensorDescription, ...] = (
    ParksterSensorDescription(
        key="parking_start",
        translation_key="parking_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda d: ms_to_datetime((d.current or {}).get("checkInTime")),
    ),
    ParksterSensorDescription(
        key="parking_end",
        translation_key="parking_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda d: ms_to_datetime((d.current or {}).get("timeoutTime")),
    ),
    ParksterSensorDescription(
        key="remaining_time",
        translation_key="remaining_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value_fn=_remaining_minutes,
    ),
    ParksterSensorDescription(
        key="zone",
        translation_key="zone",
        value_fn=lambda d: _zone(d.current).get("name"),
        attrs_fn=_zone_attrs,
    ),
    ParksterSensorDescription(
        key="car",
        translation_key="car",
        value_fn=lambda d: _car(d.current).get("licenseNbr"),
        attrs_fn=lambda d: {
            "name": (_car(d.current).get("carPersonalization") or {}).get("name")
        },
    ),
    ParksterSensorDescription(
        key="cost",
        translation_key="cost",
        device_class=SensorDeviceClass.MONETARY,
        value_fn=_cost,
    ),
    ParksterSensorDescription(
        key="long_term_parkings",
        translation_key="long_term_parkings",
        value_fn=lambda d: len(d.long_term),
        attrs_fn=lambda d: {
            "parkings": [
                {"id": p.get("id"), "license_plate": _car(p).get("licenseNbr")}
                for p in d.long_term
            ]
        },
    ),
    ParksterSensorDescription(
        key="favorite_zones",
        translation_key="favorite_zones",
        value_fn=lambda d: len(_favorites(d.account)),
        attrs_fn=lambda d: {"zones": _favorites(d.account)},
    ),
    ParksterSensorDescription(
        key="cars",
        translation_key="cars",
        value_fn=lambda d: len(d.account.get("cars") or []),
        attrs_fn=lambda d: {"cars": _cars(d)},
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ParksterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    async_add_entities(
        ParksterSensor(entry.runtime_data, description) for description in SENSORS
    )


class ParksterSensor(ParksterEntity, SensorEntity):
    """A Parkster sensor."""

    entity_description: ParksterSensorDescription

    def __init__(self, coordinator, description: ParksterSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_added_to_hass(self) -> None:
        """Count the remaining time down locally instead of polling."""
        await super().async_added_to_hass()
        if self.entity_description.key == "remaining_time":
            self.async_on_remove(
                async_track_time_interval(
                    self.hass, self._tick, timedelta(minutes=1)
                )
            )

    @callback
    def _tick(self, _now: datetime) -> None:
        if self.coordinator.data.current is not None:
            self.async_write_ha_state()

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def native_unit_of_measurement(self) -> str | None:
        if self.entity_description.device_class is SensorDeviceClass.MONETARY:
            currency = (self.coordinator.data.current or {}).get("currency") or {}
            return currency.get("code") or "SEK"
        return self.entity_description.native_unit_of_measurement

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
