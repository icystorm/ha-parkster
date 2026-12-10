"""Tests for buttons, the extension option and the phone notifications."""

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.parkster.const import DOMAIN

from .conftest import LOGIN_URL, load

API = "https://api.parkster.se/api/mobile/v2"
NOW = "2024-02-08T14:00:00+00:00"
PHONE = "mobile_app_test_phone"


@pytest.fixture
def entry_with_phone() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id="12345",
        data={"username": "u", "password": "p"},
        options={"notify_service": PHONE, "extend_minutes": 20},
    )


async def _setup(hass, entry, aioclient_mock, fixture):
    aioclient_mock.get(LOGIN_URL, json=load(fixture))
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _extended(minutes: int) -> dict:
    parking = load("login_parking.json")["shortTermParkings"][0]
    parking["timeoutTime"] += minutes * 60 * 1000
    return parking


@pytest.mark.freeze_time(NOW)
async def test_live_activity_and_push_on_parking(hass, aioclient_mock, entry_with_phone):
    calls = async_mock_service(hass, "notify", PHONE)
    await _setup(hass, entry_with_phone, aioclient_mock, "login_parking.json")

    live, push = calls
    entry_id = entry_with_phone.entry_id
    assert live.data["data"]["live_update"] is True
    assert live.data["data"]["chronometer"] is True
    assert live.data["data"]["when"] == 1707401800
    assert live.data["data"]["tag"] == f"parkster_live_{entry_id}"
    assert live.data["title"] == "Ringvägen 10 · ABC123"
    assert live.data["data"]["critical_text"].startswith("until ")

    actions = push.data["data"]["actions"]
    assert actions[0] == {"action": f"PARKSTER_EXTEND|{entry_id}", "title": "+20 min"}
    assert actions[1]["action"] == f"PARKSTER_STOP|{entry_id}"
    assert actions[1]["destructive"] is True
    assert "push" not in push.data["data"]


@pytest.mark.freeze_time(NOW)
async def test_extend_tap_extends_by_option_and_updates_quietly(
    hass, aioclient_mock, entry_with_phone
):
    calls = async_mock_service(hass, "notify", PHONE)
    await _setup(hass, entry_with_phone, aioclient_mock, "login_parking.json")
    aioclient_mock.put(f"{API}/parkings/short-term/555/timeout", json=_extended(20))

    hass.bus.async_fire(
        "mobile_app_notification_action",
        {"action": f"PARKSTER_EXTEND|{entry_with_phone.entry_id}"},
    )
    await hass.async_block_till_done()

    put = [c for c in aioclient_mock.mock_calls if c[0].upper() == "PUT"]
    assert dict(put[0][2])["offset"] == "50"  # 30 min booked + 20
    live, push = calls[2], calls[3]
    assert live.data["data"]["when"] == 1707401800 + 20 * 60
    assert push.data["data"]["push"] == {"interruption-level": "passive"}


async def test_stop_tap_stops_and_clears(hass, aioclient_mock, entry_with_phone):
    calls = async_mock_service(hass, "notify", PHONE)
    await _setup(hass, entry_with_phone, aioclient_mock, "login_parking.json")
    aioclient_mock.post(
        f"{API}/parkings/short-term/555/park-out",
        json=load("login_parking.json")["shortTermParkings"][0],
    )

    hass.bus.async_fire(
        "mobile_app_notification_action",
        {"action": f"PARKSTER_STOP|{entry_with_phone.entry_id}"},
    )
    await hass.async_block_till_done()

    cleared = [c.data["data"]["tag"] for c in calls[2:] if c.data["message"] == "clear_notification"]
    entry_id = entry_with_phone.entry_id
    assert cleared == [f"parkster_live_{entry_id}", f"parkster_push_{entry_id}"]
    assert hass.states.get("binary_sensor.parkster_parking_active").state == "off"


async def test_foreign_action_ignored(hass, aioclient_mock, entry_with_phone):
    async_mock_service(hass, "notify", PHONE)
    await _setup(hass, entry_with_phone, aioclient_mock, "login_parking.json")
    hass.bus.async_fire("mobile_app_notification_action", {"action": "WASCH_STORNO|x|1"})
    hass.bus.async_fire("mobile_app_notification_action", {"action": "PARKSTER_STOP|other"})
    await hass.async_block_till_done()
    assert not [c for c in aioclient_mock.mock_calls if c[0].upper() == "POST"]


async def test_failed_action_reports_error(hass, aioclient_mock, entry_with_phone):
    calls = async_mock_service(hass, "notify", PHONE)
    await _setup(hass, entry_with_phone, aioclient_mock, "login_parking.json")
    aioclient_mock.post(
        f"{API}/parkings/short-term/555/park-out",
        status=400,
        json={"errorCode": 1, "data": {"displayMessage": "Nope"}},
    )
    hass.bus.async_fire(
        "mobile_app_notification_action",
        {"action": f"PARKSTER_STOP|{entry_with_phone.entry_id}"},
    )
    await hass.async_block_till_done()
    assert calls[-1].data["message"] == "Nope"


@pytest.mark.freeze_time(NOW)
async def test_no_repeat_on_unchanged_poll_and_clear_when_ended(
    hass, aioclient_mock, entry_with_phone, freezer: FrozenDateTimeFactory
):
    calls = async_mock_service(hass, "notify", PHONE)
    await _setup(hass, entry_with_phone, aioclient_mock, "login_parking.json")
    assert len(calls) == 2

    aioclient_mock.clear_requests()
    aioclient_mock.get(LOGIN_URL, json=load("login_idle.json"))
    freezer.tick(timedelta(minutes=17))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert [c.data["message"] for c in calls[2:]] == ["clear_notification"] * 2


async def test_no_phone_no_notifications(hass, aioclient_mock, config_entry):
    calls = async_mock_service(hass, "notify", PHONE)
    await _setup(hass, config_entry, aioclient_mock, "login_parking.json")
    assert calls == []


@pytest.mark.freeze_time(NOW)
async def test_buttons(hass, aioclient_mock, config_entry):
    await _setup(hass, config_entry, aioclient_mock, "login_parking.json")
    aioclient_mock.put(f"{API}/parkings/short-term/555/timeout", json=_extended(15))
    aioclient_mock.post(
        f"{API}/parkings/short-term/555/park-out",
        json=load("login_parking.json")["shortTermParkings"][0],
    )
    extend = hass.states.get("button.parkster_extend_parking")
    assert extend.attributes["extend_minutes"] == 15

    await hass.services.async_call(
        "button", "press", {"entity_id": "button.parkster_extend_parking"}, blocking=True
    )
    assert hass.states.get("sensor.parkster_parking_end").state == "2024-02-08T14:31:40+00:00"

    await hass.services.async_call(
        "button", "press", {"entity_id": "button.parkster_stop_parking"}, blocking=True
    )
    assert hass.states.get("button.parkster_stop_parking").state == "unavailable"
    assert hass.states.get("button.parkster_extend_parking").state == "unavailable"


@pytest.mark.freeze_time(NOW)
async def test_extend_action_defaults_to_option(hass, aioclient_mock, entry_with_phone):
    async_mock_service(hass, "notify", PHONE)
    await _setup(hass, entry_with_phone, aioclient_mock, "login_parking.json")
    aioclient_mock.put(f"{API}/parkings/short-term/555/timeout", json=_extended(20))
    await hass.services.async_call(DOMAIN, "extend_parking", {}, blocking=True)
    put = [c for c in aioclient_mock.mock_calls if c[0].upper() == "PUT"]
    assert dict(put[0][2])["offset"] == "50"  # 30 min booked + 20


async def test_disabled_in_options(hass, aioclient_mock):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="12345",
        data={"username": "u", "password": "p"},
        options={"notify_service": PHONE, "notify_enabled": False},
    )
    calls = async_mock_service(hass, "notify", PHONE)
    await _setup(hass, entry, aioclient_mock, "login_parking.json")
    assert calls == []


def _with_limit(limit: int) -> dict:
    login = load("login_parking.json")
    login["shortTermParkings"][0]["parkingZone"]["maxTimeoutMinutes"] = limit
    return login


@pytest.mark.freeze_time(NOW)
async def test_extend_capped_at_zone_maximum(hass, aioclient_mock, entry_with_phone):
    """30 min booked, zone allows 40: +20 becomes +10, then no more extending."""
    calls = async_mock_service(hass, "notify", PHONE)
    aioclient_mock.get(LOGIN_URL, json=_with_limit(40))
    entry_with_phone.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry_with_phone.entry_id)
    await hass.async_block_till_done()
    assert calls[1].data["data"]["actions"][0]["title"] == "+10 min"

    # Real answers carry no id, zone or car.
    answer = {"timeoutTime": _extended(10)["timeoutTime"], "cost": 0}
    aioclient_mock.put(f"{API}/parkings/short-term/555/timeout", json=answer)
    hass.bus.async_fire(
        "mobile_app_notification_action",
        {"action": f"PARKSTER_EXTEND|{entry_with_phone.entry_id}"},
    )
    await hass.async_block_till_done()

    put = [c for c in aioclient_mock.mock_calls if c[0].upper() == "PUT"]
    assert dict(put[0][2])["offset"] == "40"
    coordinator = entry_with_phone.runtime_data
    assert len(coordinator.data.short_term) == 1
    assert coordinator.data.current["id"] == 555
    push = calls[3]
    assert [a["action"] for a in push.data["data"]["actions"]] == [
        f"PARKSTER_STOP|{entry_with_phone.entry_id}"
    ]

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": "button.parkster_extend_parking"},
            blocking=True,
        )
    assert len([c for c in aioclient_mock.mock_calls if c[0].upper() == "PUT"]) == 1
