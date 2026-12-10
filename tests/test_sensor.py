"""Tests for sensors, coordinator and diagnostics."""

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN

from .conftest import LOGIN_URL, load

# checkInTime 1707400000000 = 2024-02-08T13:46:40Z, timeoutTime +30 min
NOW = "2024-02-08T14:00:00+00:00"


async def _setup(hass, config_entry):
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.freeze_time(NOW)
async def test_active_parking(hass, aioclient_mock, config_entry):
    aioclient_mock.get(LOGIN_URL, json=load("login_parking.json"))
    await _setup(hass, config_entry)

    assert hass.states.get("binary_sensor.parkster_parking_active").state == STATE_ON
    assert (
        hass.states.get("sensor.parkster_parking_start").state
        == "2024-02-08T13:46:40+00:00"
    )
    assert (
        hass.states.get("sensor.parkster_parking_end").state
        == "2024-02-08T14:16:40+00:00"
    )
    assert hass.states.get("sensor.parkster_remaining_time").state == "16"

    zone = hass.states.get("sensor.parkster_parking_zone")
    assert zone.state == "Ringvägen 10"
    assert zone.attributes["zone_code"] == "80500"
    assert zone.attributes["city"] == "Stockholm"
    assert zone.attributes["parkings"][0]["license_plate"] == "ABC123"

    car = hass.states.get("sensor.parkster_parked_car")
    assert car.state == "ABC123"
    assert car.attributes["name"] == "Volvo"

    cost = hass.states.get("sensor.parkster_parking_cost")
    assert cost.state == "17.5"
    assert cost.attributes["unit_of_measurement"] == "SEK"

    long_term = hass.states.get("sensor.parkster_long_term_parkings")
    assert long_term.state == "1"
    assert long_term.attributes["parkings"] == [{"id": 777, "license_plate": "XYZ789"}]
    assert hass.states.get("sensor.parkster_cars").state == "2"

    # Ends 16:40 min from now; that is past the 15 min idle interval.
    assert config_entry.runtime_data.update_interval == timedelta(minutes=15)


async def test_no_parking(hass, aioclient_mock, config_entry):
    aioclient_mock.get(LOGIN_URL, json=load("login_idle.json"))
    await _setup(hass, config_entry)

    assert hass.states.get("binary_sensor.parkster_parking_active").state == STATE_OFF
    for entity in (
        "sensor.parkster_parking_start",
        "sensor.parkster_parking_end",
        "sensor.parkster_remaining_time",
        "sensor.parkster_parking_zone",
        "sensor.parkster_parked_car",
        "sensor.parkster_parking_cost",
    ):
        assert hass.states.get(entity).state == STATE_UNKNOWN, entity
    assert hass.states.get("sensor.parkster_long_term_parkings").state == "0"
    assert config_entry.runtime_data.update_interval == timedelta(minutes=15)


@pytest.mark.freeze_time("2024-02-08T14:13:40+00:00")
async def test_poll_right_after_parking_end(hass, aioclient_mock, config_entry):
    """Ends in 3 min: next poll 30 s after the end, not at the idle rate."""
    aioclient_mock.get(LOGIN_URL, json=load("login_parking.json"))
    await _setup(hass, config_entry)
    assert config_entry.runtime_data.update_interval == timedelta(minutes=3, seconds=30)


async def test_remaining_time_counts_down_without_polling(
    hass, aioclient_mock, config_entry, freezer: FrozenDateTimeFactory
):
    freezer.move_to(NOW)
    aioclient_mock.get(LOGIN_URL, json=load("login_parking.json"))
    await _setup(hass, config_entry)
    assert hass.states.get("sensor.parkster_remaining_time").state == "16"

    freezer.tick(timedelta(minutes=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert hass.states.get("sensor.parkster_remaining_time").state == "11"
    assert aioclient_mock.call_count == 1


async def test_earliest_ending_parking_is_shown(hass, aioclient_mock, config_entry):
    data = load("login_parking.json")
    later = dict(data["shortTermParkings"][0], id=556, timeoutTime=1707409000000)
    later["car"] = {"id": 2, "licenseNbr": "XYZ789"}
    data["shortTermParkings"].insert(0, later)
    aioclient_mock.get(LOGIN_URL, json=data)
    await _setup(hass, config_entry)

    assert hass.states.get("sensor.parkster_parked_car").state == "ABC123"
    assert len(hass.states.get("sensor.parkster_parking_zone").attributes["parkings"]) == 2


async def test_auth_failure_on_setup_starts_reauth(hass, aioclient_mock, config_entry):
    aioclient_mock.get(LOGIN_URL, status=401)
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert flows and flows[0]["context"]["source"] == "reauth"


async def test_setup_retry_when_unreachable(hass, aioclient_mock, config_entry):
    aioclient_mock.get(LOGIN_URL, status=500)
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_parking_ends_switches_to_idle(
    hass, aioclient_mock, config_entry, freezer: FrozenDateTimeFactory
):
    freezer.move_to(NOW)
    aioclient_mock.get(LOGIN_URL, json=load("login_parking.json"))
    await _setup(hass, config_entry)
    assert hass.states.get("binary_sensor.parkster_parking_active").state == STATE_ON

    aioclient_mock.clear_requests()
    aioclient_mock.get(LOGIN_URL, json=load("login_idle.json"))
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert hass.states.get("binary_sensor.parkster_parking_active").state == STATE_OFF
    assert config_entry.runtime_data.update_interval == timedelta(minutes=15)


async def test_entities_unavailable_on_error(
    hass, aioclient_mock, config_entry, freezer: FrozenDateTimeFactory
):
    aioclient_mock.get(LOGIN_URL, json=load("login_idle.json"))
    await _setup(hass, config_entry)

    aioclient_mock.clear_requests()
    aioclient_mock.get(LOGIN_URL, status=500)
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert hass.states.get("sensor.parkster_cars").state == STATE_UNAVAILABLE


async def test_unload(hass, aioclient_mock, config_entry):
    aioclient_mock.get(LOGIN_URL, json=load("login_idle.json"))
    await _setup(hass, config_entry)
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED


async def test_diagnostics_redacts(hass, aioclient_mock, config_entry, hass_client):
    aioclient_mock.get(LOGIN_URL, json=load("login_parking.json"))
    await _setup(hass, config_entry)

    diag = await get_diagnostics_for_config_entry(hass, hass_client, config_entry)
    text = str(diag)
    for secret in ("secret", "user@example.com", "ABC123", "XYZ789"):
        assert secret not in text
    assert diag["account"]["shortTermParkings"][0]["parkingZone"]["zoneCode"] == "80500"
