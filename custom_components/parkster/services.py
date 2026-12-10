"""Actions for Parkster: start, extend, stop and estimate a parking."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_CONFIG_ENTRY_ID, ATTR_LATITUDE, ATTR_LONGITUDE
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .api import ParksterError
from .const import DOMAIN, ZONE_SEARCH_RADIUS
from .coordinator import ParksterCoordinator, ms_to_datetime

ATTR_ZONE_CODE = "zone_code"
ATTR_ZONE_ID = "zone_id"
ATTR_LICENSE_PLATE = "license_plate"
ATTR_DURATION = "duration"
ATTR_PAYMENT_ACCOUNT_ID = "payment_account_id"
ATTR_PARKING_ID = "parking_id"

SERVICE_START = "start_parking"
SERVICE_EXTEND = "extend_parking"
SERVICE_STOP = "stop_parking"
SERVICE_ESTIMATE = "estimate_cost"

_ENTRY = {vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string}
_MINUTES = vol.All(vol.Coerce(int), vol.Range(min=1, max=24 * 60))

PARKING_SCHEMA = vol.All(
    vol.Schema(
        {
            **_ENTRY,
            vol.Optional(ATTR_ZONE_CODE): vol.All(cv.string, vol.Strip),
            vol.Optional(ATTR_ZONE_ID): vol.Coerce(int),
            vol.Optional(ATTR_LICENSE_PLATE): cv.string,
            vol.Required(ATTR_DURATION): _MINUTES,
            vol.Optional(ATTR_PAYMENT_ACCOUNT_ID): cv.string,
            vol.Inclusive(ATTR_LATITUDE, "position"): cv.latitude,
            vol.Inclusive(ATTR_LONGITUDE, "position"): cv.longitude,
        }
    ),
    cv.has_at_least_one_key(ATTR_ZONE_CODE, ATTR_ZONE_ID),
)
EXTEND_SCHEMA = vol.Schema(
    {
        **_ENTRY,
        vol.Optional(ATTR_PARKING_ID): vol.Coerce(int),
        vol.Required(ATTR_DURATION): _MINUTES,
    }
)
STOP_SCHEMA = vol.Schema({**_ENTRY, vol.Optional(ATTR_PARKING_ID): vol.Coerce(int)})


def _coordinator(hass: HomeAssistant, call: ServiceCall) -> ParksterCoordinator:
    entry_id = call.data.get(ATTR_CONFIG_ENTRY_ID)
    if entry_id:
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN:
            raise ServiceValidationError("Unknown Parkster config entry")
    else:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if len(entries) != 1:
            raise ServiceValidationError(
                "Set config_entry_id: there is not exactly one loaded Parkster account"
            )
        entry = entries[0]
    if entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError("The Parkster account is not loaded")
    return entry.runtime_data


def _normalize_plate(plate: str) -> str:
    return "".join(plate.split()).upper()


def _car_id(coordinator: ParksterCoordinator, plate: str | None) -> int:
    cars = coordinator.data.account.get("cars") or []
    if plate is None:
        if len(cars) == 1:
            return cars[0]["id"]
        raise ServiceValidationError(
            "Set license_plate: the account has "
            f"{len(cars)} cars"
        )
    for car in cars:
        if _normalize_plate(car.get("licenseNbr", "")) == _normalize_plate(plate):
            return car["id"]
    raise ServiceValidationError(f"No car with license plate {plate} in the account")


def _payment_account(coordinator: ParksterCoordinator, given: str | None) -> str:
    """Accept a full ID (PRIVATE:123) or a type (private, at_work)."""
    accounts = coordinator.data.account.get("paymentAccounts") or []
    if given:
        for acc in accounts:
            if given.upper() in (acc.get("paymentAccountId", "").upper(), str(acc.get("type", "")).upper()):
                return acc["paymentAccountId"]
        if ":" in given:
            return given
        raise ServiceValidationError(f"No payment account {given} in the account")
    private = [a for a in accounts if a.get("type") == "PRIVATE"]
    for acc in private or accounts:
        if acc.get("paymentAccountId"):
            return acc["paymentAccountId"]
    return f"PRIVATE:{coordinator.data.account['id']}"


async def _zone(
    hass: HomeAssistant, coordinator: ParksterCoordinator, data: dict[str, Any]
) -> dict[str, Any]:
    """Resolve zone id or zone code to full zone details (with fee zone)."""
    client = coordinator.client
    zone_id: int | None = data.get(ATTR_ZONE_ID)
    code: str | None = data.get(ATTR_ZONE_CODE)

    if zone_id is None and code:
        account = coordinator.data.account
        favorites = [
            f.get("parkingZone") or {} for f in account.get("favorites") or []
        ] + list(account.get("favoriteZones") or [])
        zone_id = next(
            (z["id"] for z in favorites if z.get("zoneCode") == code and "id" in z),
            None,
        )
    if zone_id is None and code:
        lat = data.get(ATTR_LATITUDE, hass.config.latitude)
        lon = data.get(ATTR_LONGITUDE, hass.config.longitude)
        nearby = await client.search_zones_by_location(lat, lon, ZONE_SEARCH_RADIUS)
        zone_id = next((z["id"] for z in nearby if z.get("zoneCode") == code), None)
    if zone_id is None and code:
        found = await client.search_zones(code, coordinator.data.account["id"])
        zone_id = next((z["id"] for z in found if z.get("zoneCode") == code), None)
    if zone_id is None:
        raise ServiceValidationError(f"Parking zone {code} not found")

    if zone_id not in coordinator.zone_cache:
        coordinator.zone_cache[zone_id] = await client.get_zone(zone_id)
    return coordinator.zone_cache[zone_id]


def _running_parking_id(coordinator: ParksterCoordinator, given: int | None) -> int:
    running = coordinator.data.short_term
    if given is not None:
        return given
    if len(running) == 1:
        return running[0]["id"]
    if not running:
        raise ServiceValidationError("No parking is running")
    raise ServiceValidationError(
        "Set parking_id: several parkings are running"
    )


def _summary(parking: dict[str, Any]) -> dict[str, Any]:
    zone = parking.get("parkingZone") or {}
    end = ms_to_datetime(parking.get("timeoutTime"))
    return {
        "parking_id": parking.get("id"),
        "zone": zone.get("name"),
        "zone_code": zone.get("zoneCode"),
        "license_plate": (parking.get("car") or {}).get("licenseNbr"),
        "ends": end.isoformat() if end else None,
        "cost": parking.get("totalCost", parking.get("cost")),
        "currency": (parking.get("currency") or {}).get("code"),
    }


async def _parking_args(
    hass: HomeAssistant, coordinator: ParksterCoordinator, data: dict[str, Any]
) -> tuple[int, int, int, str, int]:
    zone = await _zone(hass, coordinator, data)
    fee_zone_id = (zone.get("feeZone") or {}).get("id")
    if fee_zone_id is None:
        raise HomeAssistantError(f"Parkster returned no fee zone for {zone.get('name')}")
    return (
        zone["id"],
        fee_zone_id,
        _car_id(coordinator, data.get(ATTR_LICENSE_PLATE)),
        _payment_account(coordinator, data.get(ATTR_PAYMENT_ACCOUNT_ID)),
        data[ATTR_DURATION],
    )


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the Parkster actions."""

    async def start(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator(hass, call)
        try:
            args = await _parking_args(hass, coordinator, call.data)
            parking = await coordinator.client.start_parking(*args)
        except ParksterError as err:
            raise HomeAssistantError(f"Could not start parking: {err}") from err
        coordinator.apply_parking(parking)
        return _summary(parking)

    async def extend(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator(hass, call)
        parking_id = _running_parking_id(coordinator, call.data.get(ATTR_PARKING_ID))
        try:
            parking = await coordinator.client.extend_parking(
                parking_id, call.data[ATTR_DURATION]
            )
        except ParksterError as err:
            raise HomeAssistantError(f"Could not extend parking: {err}") from err
        coordinator.apply_parking(parking)
        return _summary(parking)

    async def stop(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator(hass, call)
        parking_id = _running_parking_id(coordinator, call.data.get(ATTR_PARKING_ID))
        try:
            parking = await coordinator.client.stop_parking(parking_id)
        except ParksterError as err:
            raise HomeAssistantError(f"Could not stop parking: {err}") from err
        coordinator.apply_parking({**parking, "id": parking_id}, ended=True)
        return _summary(parking)

    async def estimate(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator(hass, call)
        try:
            args = await _parking_args(hass, coordinator, call.data)
            result = await coordinator.client.estimate_cost(*args)
        except ParksterError as err:
            raise HomeAssistantError(f"Could not estimate cost: {err}") from err
        return {"amount": result.get("amount"), "currency": result.get("currency")}

    hass.services.async_register(
        DOMAIN, SERVICE_START, start, PARKING_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_EXTEND, extend, EXTEND_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_STOP, stop, STOP_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_ESTIMATE, estimate, PARKING_SCHEMA, SupportsResponse.ONLY
    )
