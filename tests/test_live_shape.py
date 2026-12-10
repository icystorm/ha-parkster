"""Tests against the response shape seen from the live API (anonymised)."""

from homeassistant.exceptions import ServiceValidationError
import pytest
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)

from custom_components.parkster.const import DOMAIN

from .conftest import LOGIN_URL, load

API = "https://api.parkster.se/api/mobile/v2"


async def _setup(hass, config_entry, aioclient_mock, data=None):
    aioclient_mock.get(LOGIN_URL, json=data or load("login_live_idle.json"))
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()


def _post_form(aioclient_mock) -> dict:
    (call,) = [c for c in aioclient_mock.mock_calls if c[0].upper() == "POST"]
    return dict(call[2])


async def test_sensors(hass, aioclient_mock, config_entry):
    await _setup(hass, config_entry, aioclient_mock)
    assert hass.states.get("binary_sensor.parkster_account_blocked").state == "off"
    fav = hass.states.get("sensor.parkster_favorite_zones")
    assert fav.state == "2"
    assert fav.attributes["zones"][1] == {
        "zone_id": 21438,
        "zone_code": "8465",
        "zone": "Rissne zon E",
        "city": "Sundbyberg",
    }
    cars = hass.states.get("sensor.parkster_cars").attributes["cars"]
    assert cars[0]["name"] is None


async def test_blocked(hass, aioclient_mock, config_entry):
    data = load("login_live_idle.json") | {"blocked": True}
    await _setup(hass, config_entry, aioclient_mock, data)
    assert hass.states.get("binary_sensor.parkster_account_blocked").state == "on"


@pytest.mark.parametrize(
    ("given", "expected"),
    [(None, "PRIVATE:5000001"), ("at_work", "AT_WORK:170001"), ("AT_WORK:170001", "AT_WORK:170001")],
)
async def test_start_from_favorite_with_payment_account(
    hass, aioclient_mock, config_entry, given, expected
):
    await _setup(hass, config_entry, aioclient_mock)
    aioclient_mock.get(
        f"{API}/parking-zones/21438",
        json={"id": 21438, "name": "Rissne zon E", "zoneCode": "8465", "feeZone": {"id": 77}},
    )
    aioclient_mock.post(f"{API}/parkings/short-term", json={"id": 1, "timeoutTime": 0})
    data = {"zone_code": "8465", "duration": 15, "license_plate": "XYZ 789"}
    if given:
        data["payment_account_id"] = given
    await hass.services.async_call(DOMAIN, "start_parking", data, blocking=True)

    form = _post_form(aioclient_mock)
    assert form["parkingZoneId"] == "21438"
    assert form["feeZoneId"] == "77"
    assert form["carId"] == "11000001"
    assert form["paymentAccountId"] == expected
    # Favourite hit: no location or text search.
    assert not [c for c in aioclient_mock.mock_calls if "search" in c[1].path]


async def test_unknown_payment_account(hass, aioclient_mock, config_entry):
    await _setup(hass, config_entry, aioclient_mock)
    aioclient_mock.get(f"{API}/parking-zones/21438", json={"id": 21438, "feeZone": {"id": 77}})
    with pytest.raises(ServiceValidationError, match="payment account"):
        await hass.services.async_call(
            DOMAIN,
            "start_parking",
            {"zone_id": 21438, "duration": 15, "license_plate": "XYZ789", "payment_account_id": "business"},
            blocking=True,
        )


async def test_diagnostics_hide_personal_data(hass, aioclient_mock, config_entry, hass_client):
    await _setup(hass, config_entry, aioclient_mock)
    text = str(await get_diagnostics_for_config_entry(hass, hass_client, config_entry))
    for secret in ("Anna", "Example street 1", "AB1234", "XYZ789", "user@example.com", "1234'"):
        assert secret not in text
    assert "Rissne zon E" in text
