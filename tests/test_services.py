"""Tests for the Parkster actions."""

import pytest

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.parkster.const import DOMAIN

from .conftest import LOGIN_URL, load

API = "https://api.parkster.se/api/mobile/v2"
NOW = "2024-02-08T14:00:00+00:00"


def _zone(zone_id: int = 17429, code: str = "80500") -> dict:
    return {
        "id": zone_id,
        "name": "Ringvägen 10",
        "zoneCode": code,
        "city": {"name": "Stockholm"},
        "feeZone": {"id": 9, "currency": {"code": "SEK"}, "parkingFees": []},
    }


def _form(call) -> dict:
    """Decode the form body of a recorded mock call."""
    _, _, data, _ = call
    return dict(data)


async def _setup(hass, config_entry, aioclient_mock, fixture="login_idle.json", data=None):
    aioclient_mock.get(LOGIN_URL, json=data or load(fixture))
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()


def _calls(aioclient_mock, method: str, path: str) -> list:
    return [
        c
        for c in aioclient_mock.mock_calls
        if c[0].upper() == method and c[1].path == f"/api/mobile/v2{path}"
    ]


@pytest.mark.freeze_time(NOW)
async def test_start_parking_by_zone_code_near_home(hass, aioclient_mock, config_entry):
    await _setup(hass, config_entry, aioclient_mock)
    aioclient_mock.get(
        f"{API}/parking-zones/location-search",
        json={"parkingZonesAtPosition": [], "parkingZonesNearbyPosition": [_zone()]},
    )
    aioclient_mock.get(f"{API}/parking-zones/17429", json=_zone())
    parking = load("login_parking.json")["shortTermParkings"][0]
    aioclient_mock.post(f"{API}/parkings/short-term", json=parking)

    response = await hass.services.async_call(
        DOMAIN,
        "start_parking",
        {"zone_code": "80500", "duration": 30},
        blocking=True,
        return_response=True,
    )

    (call,) = _calls(aioclient_mock, "POST", "/parkings/short-term")
    form = _form(call)
    assert form["parkingZoneId"] == "17429"
    assert form["feeZoneId"] == "9"
    assert form["carId"] == "1"
    assert form["paymentAccountId"] == "PRIVATE:12345"
    assert form["timeout"] == "30"
    assert form["platform"] == "android"

    search = _calls(aioclient_mock, "GET", "/parking-zones/location-search")[0]
    assert search[1].query["searchLat"] == f"{hass.config.latitude:.6f}"

    assert response["zone_code"] == "80500"
    assert response["parking_id"] == 555
    # The answer updates the entities directly, without another login call.
    assert hass.states.get("binary_sensor.parkster_parking_active").state == "on"
    assert len(_calls(aioclient_mock, "GET", "/people/login")) == 1


async def test_start_uses_favorite_zone_and_caches_it(hass, aioclient_mock, config_entry):
    data = load("login_idle.json")
    data["favoriteZones"] = [{"id": 17429, "name": "Ringvägen 10", "zoneCode": "80500"}]
    await _setup(hass, config_entry, aioclient_mock, data=data)
    aioclient_mock.get(f"{API}/parking-zones/17429", json=_zone())
    aioclient_mock.get(
        f"{API}/parkings/short-term/probable-cost", json={"amount": 12.5, "currency": "SEK"}
    )

    for _ in range(2):
        response = await hass.services.async_call(
            DOMAIN,
            "estimate_cost",
            {"zone_code": "80500", "duration": 60},
            blocking=True,
            return_response=True,
        )

    assert response == {"amount": 12.5, "currency": "SEK"}
    assert not _calls(aioclient_mock, "GET", "/parking-zones/location-search")
    assert len(_calls(aioclient_mock, "GET", "/parking-zones/17429")) == 1
    cost_call = _calls(aioclient_mock, "GET", "/parkings/short-term/probable-cost")[0]
    assert cost_call[1].query["timeout"] == "60"


async def test_zone_falls_back_to_text_search(hass, aioclient_mock, config_entry):
    await _setup(hass, config_entry, aioclient_mock)
    aioclient_mock.get(
        f"{API}/parking-zones/location-search",
        json={"parkingZonesAtPosition": [], "parkingZonesNearbyPosition": []},
    )
    aioclient_mock.get(f"{API}/parking-zones/search", json={"parkingZones": [_zone()]})
    aioclient_mock.get(f"{API}/parking-zones/17429", json=_zone())
    aioclient_mock.get(
        f"{API}/parkings/short-term/probable-cost", json={"amount": 5, "currency": "SEK"}
    )

    await hass.services.async_call(
        DOMAIN,
        "estimate_cost",
        {"zone_code": "80500", "duration": 10},
        blocking=True,
        return_response=True,
    )
    search = _calls(aioclient_mock, "GET", "/parking-zones/search")[0]
    assert search[1].query["query"] == "80500"
    assert search[1].query["userId"] == "12345"


async def test_unknown_zone(hass, aioclient_mock, config_entry):
    await _setup(hass, config_entry, aioclient_mock)
    aioclient_mock.get(
        f"{API}/parking-zones/location-search",
        json={"parkingZonesAtPosition": [], "parkingZonesNearbyPosition": []},
    )
    aioclient_mock.get(f"{API}/parking-zones/search", json={"parkingZones": []})
    with pytest.raises(ServiceValidationError, match="not found"):
        await hass.services.async_call(
            DOMAIN, "start_parking", {"zone_code": "1", "duration": 10}, blocking=True
        )
    assert not _calls(aioclient_mock, "POST", "/parkings/short-term")


async def test_license_plate_required_with_several_cars(hass, aioclient_mock, config_entry):
    await _setup(hass, config_entry, aioclient_mock, "login_parking.json")
    aioclient_mock.get(f"{API}/parking-zones/17429", json=_zone())
    with pytest.raises(ServiceValidationError, match="license_plate"):
        await hass.services.async_call(
            DOMAIN, "start_parking", {"zone_id": 17429, "duration": 10}, blocking=True
        )

    aioclient_mock.post(
        f"{API}/parkings/short-term",
        json=load("login_parking.json")["shortTermParkings"][0],
    )
    await hass.services.async_call(
        DOMAIN,
        "start_parking",
        {"zone_id": 17429, "duration": 10, "license_plate": "xyz 789"},
        blocking=True,
    )
    form = _form(_calls(aioclient_mock, "POST", "/parkings/short-term")[0])
    assert form["carId"] == "2"


async def test_start_error_message_from_parkster(hass, aioclient_mock, config_entry):
    await _setup(hass, config_entry, aioclient_mock)
    aioclient_mock.get(f"{API}/parking-zones/17429", json=_zone())
    aioclient_mock.post(
        f"{API}/parkings/short-term",
        status=400,
        json={"errorCode": 26, "data": {"displayMessage": "You already have an active parking"}},
    )
    with pytest.raises(HomeAssistantError, match="already have an active parking"):
        await hass.services.async_call(
            DOMAIN, "start_parking", {"zone_id": 17429, "duration": 10}, blocking=True
        )


async def test_zone_code_or_id_required(hass, aioclient_mock, config_entry):
    await _setup(hass, config_entry, aioclient_mock)
    with pytest.raises(Exception):
        await hass.services.async_call(
            DOMAIN, "start_parking", {"duration": 10}, blocking=True
        )


@pytest.mark.freeze_time(NOW)
async def test_extend_running_parking(hass, aioclient_mock, config_entry):
    await _setup(hass, config_entry, aioclient_mock, "login_parking.json")
    extended = load("login_parking.json")["shortTermParkings"][0]
    extended["timeoutTime"] += 30 * 60 * 1000
    aioclient_mock.put(f"{API}/parkings/short-term/555/timeout", json=extended)

    response = await hass.services.async_call(
        DOMAIN, "extend_parking", {"duration": 30}, blocking=True, return_response=True
    )

    assert _form(_calls(aioclient_mock, "PUT", "/parkings/short-term/555/timeout")[0])[
        "offset"
    ] == "60"  # new total: 30 min booked + 30 min
    assert response["ends"] == "2024-02-08T14:46:40+00:00"
    assert hass.states.get("sensor.parkster_parking_end").state == "2024-02-08T14:46:40+00:00"


async def test_stop_running_parking(hass, aioclient_mock, config_entry):
    await _setup(hass, config_entry, aioclient_mock, "login_parking.json")
    parking = load("login_parking.json")["shortTermParkings"][0]
    aioclient_mock.post(f"{API}/parkings/short-term/555/park-out", json=parking)

    await hass.services.async_call(DOMAIN, "stop_parking", {}, blocking=True)

    assert _calls(aioclient_mock, "POST", "/parkings/short-term/555/park-out")
    assert hass.states.get("binary_sensor.parkster_parking_active").state == "off"
    assert len(_calls(aioclient_mock, "GET", "/people/login")) == 1


async def test_stop_without_parking(hass, aioclient_mock, config_entry):
    await _setup(hass, config_entry, aioclient_mock)
    with pytest.raises(ServiceValidationError, match="No parking"):
        await hass.services.async_call(DOMAIN, "stop_parking", {}, blocking=True)


async def test_several_parkings_need_id(hass, aioclient_mock, config_entry):
    data = load("login_parking.json")
    data["shortTermParkings"].append(dict(data["shortTermParkings"][0], id=556))
    await _setup(hass, config_entry, aioclient_mock, data=data)
    with pytest.raises(ServiceValidationError, match="parking_id"):
        await hass.services.async_call(DOMAIN, "stop_parking", {}, blocking=True)


async def test_action_without_loaded_entry(hass, aioclient_mock, config_entry):
    await _setup(hass, config_entry, aioclient_mock)
    await hass.config_entries.async_unload(config_entry.entry_id)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "stop_parking", {}, blocking=True)
    with pytest.raises(ServiceValidationError, match="not loaded"):
        await hass.services.async_call(
            DOMAIN,
            "stop_parking",
            {"config_entry_id": config_entry.entry_id},
            blocking=True,
        )
