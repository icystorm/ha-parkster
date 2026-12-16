"""Tests for stopping the parking when driving off."""

from datetime import timedelta
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.parkster.autostop import distance_m
from custom_components.parkster.const import DOMAIN

from .conftest import LOGIN_URL, load

API = "https://api.parkster.se/api/mobile/v2"
NOW = "2024-02-08T14:00:00+00:00"
PHONE = "mobile_app_test_phone"
TRACKER = "device_tracker.phone"
AUDIO = "sensor.phone_audio_output"
ACTIVITY = "sensor.phone_activity"
CAR = (59.31, 18.07)  # zone position in login_parking.json = start position
FAR = (59.316, 18.07)  # about 670 m north
PARK_OUT = f"{API}/parkings/short-term/555/park-out"


def _entry(mode: str) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id="12345",
        data={"username": "u", "password": "p"},
        options={
            "notify_service": PHONE,
            "autostop": mode,
            "tracker": TRACKER,
            "audio_sensor": AUDIO,
            "activity_sensor": ACTIVITY,
        },
    )


def _at(hass, pos, speed=0, accuracy=10):
    hass.states.async_set(
        TRACKER,
        "not_home",
        {
            "latitude": pos[0],
            "longitude": pos[1],
            "gps_accuracy": accuracy,
            "speed": speed,
        },
    )


async def _setup(hass, aioclient_mock, mode):
    calls = async_mock_service(hass, "notify", PHONE)
    hass.states.async_set(AUDIO, "Built-in Speaker")
    hass.states.async_set(ACTIVITY, "Stationary")
    _at(hass, (59.32, 18.07))
    aioclient_mock.get(LOGIN_URL, json=load("login_parking.json"))
    aioclient_mock.post(PARK_OUT, json=load("login_parking.json")["shortTermParkings"][0])
    entry = _entry(mode)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, calls


def _stopped(aioclient_mock) -> bool:
    return any(c[0].upper() == "POST" and "park-out" in str(c[1]) for c in aioclient_mock.mock_calls)


def _autostop_msgs(calls):
    return [c for c in calls if "autostop" in c.data.get("data", {}).get("tag", "")]


async def _carplay(hass):
    hass.states.async_set(AUDIO, "CarPlay")
    await hass.async_block_till_done()


async def _move(hass, pos, speed):
    _at(hass, pos, speed)
    await hass.async_block_till_done()


def test_distance():
    assert 660 < distance_m(CAR, FAR) < 680


@pytest.mark.freeze_time(NOW)
async def test_stops_after_driving_off(hass, aioclient_mock, freezer: FrozenDateTimeFactory):
    entry, calls = await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _move(hass, CAR, 0)  # walked to the car
    await _carplay(hass)
    assert any(c.data["message"] == "request_location_update" for c in calls)
    await _move(hass, CAR, 0)  # sitting in the car
    assert not _stopped(aioclient_mock)

    (question,) = _autostop_msgs(calls)  # asked as soon as CarPlay connected
    assert question.data["title"] == "Driving off?"

    await _move(hass, FAR, 12)
    assert _stopped(aioclient_mock)
    question, msg = _autostop_msgs(calls)
    assert msg.data["title"] == "Parking stopped automatically"
    assert msg.data["data"]["tag"] == question.data["data"]["tag"]
    assert "Ringvägen 10" in msg.data["message"]
    assert "17.5 SEK" in msg.data["message"]

    await _move(hass, (59.33, 18.07), 15)
    assert len(_autostop_msgs(calls)) == 2


@pytest.mark.freeze_time(NOW)
async def test_activity_counts_as_moving(hass, aioclient_mock, freezer):
    await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _move(hass, CAR, 0)
    await _carplay(hass)
    hass.states.async_set(ACTIVITY, "Automotive")
    await _move(hass, FAR, None)
    assert _stopped(aioclient_mock)


@pytest.mark.freeze_time(NOW)
async def test_no_stop_without_carplay(hass, aioclient_mock, freezer):
    _, calls = await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _move(hass, CAR, 0)
    await _move(hass, FAR, 12)  # e.g. in a taxi
    assert not _stopped(aioclient_mock)
    assert not _autostop_msgs(calls)


@pytest.mark.freeze_time(NOW)
async def test_no_stop_when_walking_away(hass, aioclient_mock, freezer):
    _, calls = await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _move(hass, CAR, 0)
    await _carplay(hass)
    hass.states.async_set(ACTIVITY, "Walking")
    await _move(hass, FAR, 1.4)
    assert not _stopped(aioclient_mock)
    assert len(_autostop_msgs(calls)) == 1  # only the question on connect


@pytest.mark.freeze_time(NOW)
async def test_no_stop_when_carplay_disconnects(hass, aioclient_mock, freezer):
    _, calls = await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _move(hass, CAR, 0)
    await _carplay(hass)
    hass.states.async_set(AUDIO, "Built-in Speaker")
    await hass.async_block_till_done()
    await _move(hass, FAR, 12)
    assert not _stopped(aioclient_mock)


@pytest.mark.freeze_time(NOW)
async def test_inaccurate_fix_ignored(hass, aioclient_mock, freezer):
    await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _move(hass, CAR, 0)
    await _carplay(hass)
    _at(hass, FAR, 12, accuracy=500)
    await hass.async_block_till_done()
    assert not _stopped(aioclient_mock)


@pytest.mark.freeze_time(NOW)
async def test_asks_when_not_seen_at_car(hass, aioclient_mock, freezer):
    entry, calls = await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _carplay(hass)  # e.g. in someone else's car
    await _move(hass, FAR, 12)
    assert not _stopped(aioclient_mock)
    (msg,) = _autostop_msgs(calls)
    action = msg.data["data"]["actions"][0]
    assert action["action"] == f"PARKSTER_STOP|{entry.entry_id}"

    hass.bus.async_fire("mobile_app_notification_action", {"action": action["action"]})
    await hass.async_block_till_done()
    assert _stopped(aioclient_mock)


@pytest.mark.freeze_time(NOW)
async def test_ask_mode_never_stops_itself(hass, aioclient_mock, freezer):
    _, calls = await _setup(hass, aioclient_mock, "ask")
    freezer.tick(timedelta(hours=1))
    await _move(hass, CAR, 0)
    await _carplay(hass)
    await _move(hass, FAR, 12)
    assert not _stopped(aioclient_mock)
    assert len(_autostop_msgs(calls)) == 1


@pytest.mark.freeze_time(NOW)
async def test_off_does_nothing(hass, aioclient_mock, freezer):
    _, calls = await _setup(hass, aioclient_mock, "off")
    freezer.tick(timedelta(hours=1))
    await _move(hass, CAR, 0)
    await _carplay(hass)
    await _move(hass, FAR, 12)
    assert not _stopped(aioclient_mock)
    assert not any(c.data.get("message") == "request_location_update" for c in calls)


@pytest.mark.freeze_time(NOW)
async def test_start_position_from_history(hass, aioclient_mock, freezer):
    real_car = (59.30, 18.07)  # about 1.1 km from the zone point
    with patch(
        "custom_components.parkster.autostop.positions_at", return_value=[real_car]
    ):
        await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _move(hass, real_car, 0)
    await _carplay(hass)
    await _move(hass, CAR, 12)  # zone point is 1.1 km from the real car
    assert _stopped(aioclient_mock)


@pytest.mark.freeze_time(NOW)
async def test_asks_without_carplay_when_driving_from_car(hass, aioclient_mock, freezer):
    """Live case 2026-12-10: the audio sensor never reported CarPlay."""
    entry, calls = await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _move(hass, (59.3114, 18.07), 0)  # about 150 m from the car
    hass.states.async_set(ACTIVITY, "Automotive")
    freezer.tick(timedelta(minutes=3))
    await _move(hass, FAR, None)
    assert not _stopped(aioclient_mock)
    (msg,) = _autostop_msgs(calls)
    assert msg.data["data"]["actions"][0]["action"] == f"PARKSTER_STOP|{entry.entry_id}"


@pytest.mark.freeze_time(NOW)
async def test_no_question_without_carplay_when_not_at_car(hass, aioclient_mock, freezer):
    _, calls = await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    hass.states.async_set(ACTIVITY, "Automotive")  # e.g. on a bus elsewhere
    await _move(hass, FAR, None)
    assert not _stopped(aioclient_mock)
    assert not _autostop_msgs(calls)


@pytest.mark.freeze_time(NOW)
async def test_carplay_event_while_audio_shows_speaker(hass, aioclient_mock, freezer):
    """Live case: Shortcuts updated the sensors, audio output stayed on the speaker."""
    _, calls = await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _move(hass, CAR, 0)
    hass.bus.async_fire("parkster_carplay", {"connected": True})
    await hass.async_block_till_done()
    assert any(c.data["message"] == "request_location_update" for c in calls)
    hass.states.async_set(AUDIO, "Built-in Speaker", {"x": 1})
    hass.states.async_set(AUDIO, "Bluetooth A2DP")
    await _move(hass, FAR, 12)
    assert _stopped(aioclient_mock)


@pytest.mark.freeze_time(NOW)
async def test_carplay_event_disconnect(hass, aioclient_mock, freezer):
    await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _move(hass, CAR, 0)
    hass.bus.async_fire("parkster_carplay", {"connected": True})
    hass.bus.async_fire("parkster_carplay", {"connected": "false"})
    await hass.async_block_till_done()
    await _move(hass, FAR, 12)
    assert not _stopped(aioclient_mock)


async def _carplay_event(hass, connected):
    hass.bus.async_fire("parkster_carplay", {"connected": connected})
    await hass.async_block_till_done()


@pytest.mark.freeze_time(NOW)
async def test_short_carplay_drop_keeps_drive(hass, aioclient_mock, freezer):
    """Phone unplugged for a moment 20 min into the drive: still stops."""
    await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _move(hass, CAR, 0)
    await _carplay_event(hass, True)
    freezer.tick(timedelta(minutes=20))
    await _carplay_event(hass, False)
    freezer.tick(timedelta(minutes=2))
    await _carplay_event(hass, True)
    await _move(hass, FAR, 12)
    assert _stopped(aioclient_mock)


@pytest.mark.freeze_time(NOW)
async def test_long_carplay_break_asks(hass, aioclient_mock, freezer):
    """Reconnected 30 min later far from the car: asked again, not stopped."""
    _, calls = await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _move(hass, CAR, 0)
    await _carplay_event(hass, True)
    freezer.tick(timedelta(minutes=20))
    await _carplay_event(hass, False)
    await _move(hass, (59.33, 18.07), 0)  # stopped somewhere 2 km away
    freezer.tick(timedelta(minutes=30))
    await _carplay_event(hass, True)
    await _move(hass, FAR, 12)
    assert not _stopped(aioclient_mock)
    assert len(_autostop_msgs(calls)) == 2


def test_start_fixes_keep_fix_before_and_arrival_after_check_in():
    """Live case Rissne: check-in 18:31:47, fixes 18:27:36 (driving) and 18:32:36."""
    from datetime import datetime, timezone

    from homeassistant.core import State

    from custom_components.parkster.autostop import start_fixes

    def st(hh, mm, ss, lat, lon):
        return State(
            TRACKER,
            "not_home",
            {"latitude": lat, "longitude": lon, "gps_accuracy": 10},
            last_updated=datetime(2026, 12, 10, hh, mm, ss, tzinfo=timezone.utc),
        )

    driving = (59.3965, 17.9518)
    parked = (59.3773, 17.9433)
    states = [
        st(17, 20, 0, 59.40, 17.96),  # older fix before check-in
        st(17, 27, 36, *driving),
        st(17, 31, 0, *driving),  # same fix written again
        st(17, 32, 36, *parked),
        st(17, 40, 0, *parked),
    ]
    when = datetime(2026, 12, 10, 17, 31, 47, tzinfo=timezone.utc)
    assert start_fixes(states, when) == [driving, parked]


@pytest.mark.freeze_time(NOW)
async def test_first_start_fix_on_the_road_and_long_rest(hass, aioclient_mock, freezer):
    """Live case 2026-12-16: the fix before check-in lay 470 m from the car, the
    phone then rested 27 min by the car without new fixes, and the only fix of
    the drive came 400 m from the first start fix."""
    on_road = (59.19613, 17.62103)
    car = (59.19828, 17.62811)
    with patch(
        "custom_components.parkster.autostop.positions_at",
        return_value=[on_road, car],
    ):
        _, calls = await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(minutes=15))
    await _move(hass, (59.19825, 17.62805), 0)  # walked off, phone rests here
    freezer.tick(timedelta(minutes=27))
    await _carplay_event(hass, True)
    assert len(_autostop_msgs(calls)) == 1
    freezer.tick(timedelta(minutes=1))
    await _move(hass, (59.19383, 17.62652), None)  # first fix of the drive
    assert not _stopped(aioclient_mock)
    hass.states.async_set(ACTIVITY, "Automotive")
    await hass.async_block_till_done()
    assert _stopped(aioclient_mock)


@pytest.mark.freeze_time(NOW)
async def test_first_start_fix_on_the_road_asks_without_carplay(
    hass, aioclient_mock, freezer
):
    """Same case without the CarPlay event: asked once instead."""
    on_road = (59.19613, 17.62103)
    car = (59.19828, 17.62811)
    with patch(
        "custom_components.parkster.autostop.positions_at",
        return_value=[on_road, car],
    ):
        _, calls = await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(minutes=15))
    await _move(hass, (59.19825, 17.62805), 0)
    freezer.tick(timedelta(minutes=28))
    await _move(hass, (59.19383, 17.62652), None)
    hass.states.async_set(ACTIVITY, "Automotive")
    await hass.async_block_till_done()
    assert not _stopped(aioclient_mock)
    assert len(_autostop_msgs(calls)) == 1


@pytest.mark.freeze_time(NOW)
async def test_no_stop_before_moving_from_carplay_point(hass, aioclient_mock, freezer):
    """Live case: iOS reports Automotive as soon as CarPlay connects."""
    await _setup(hass, aioclient_mock, "auto")
    freezer.tick(timedelta(hours=1))
    await _move(hass, CAR, 0)  # walked past the start point
    await _move(hass, (59.3125, 18.07), 0)  # car stands 280 m from the start
    await _carplay_event(hass, True)
    hass.states.async_set(ACTIVITY, "Automotive")
    await _move(hass, (59.313, 18.07), 0)  # 333 m from start, 55 m from CarPlay
    assert not _stopped(aioclient_mock)
    await _move(hass, (59.315, 18.07), 10)
    assert _stopped(aioclient_mock)


@pytest.mark.freeze_time(NOW)
async def test_stale_fix_by_the_car_counts_as_at_car(hass, aioclient_mock, freezer):
    """Live case Rissne: last fix 40 min before CarPlay, 30 m from the car."""
    await _setup(hass, aioclient_mock, "auto")
    await _move(hass, (59.3103, 18.07), 0)
    freezer.tick(timedelta(minutes=40))  # phone indoors, no new fix
    await _carplay_event(hass, True)
    hass.states.async_set(ACTIVITY, "Automotive")
    await _move(hass, FAR, None)
    assert _stopped(aioclient_mock)
