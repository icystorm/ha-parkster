"""Ask to stop the parking when CarPlay connects; stop it when driving off.

Every CarPlay connect (event EVENT_CARPLAY or the audio output sensor) while a
parking runs sends a question with a Stop button. A reconnect within
RECONNECT_GRACE is the same session and asks nothing.

In mode "auto" the parking is also stopped when all of these hold:
1. CarPlay is connected.
2. A recent accurate fix lies at least `drive_distance` from every start
   position and MOVE_AFTER_CARPLAY from where CarPlay connected.
3. The phone moves like a car: speed at least MIN_SPEED or Automotive.
4. The user was at the car: a fix within `near_distance` of a start position
   (or the first fix after leaving it) was seen at most NEAR_WINDOW before
   CarPlay connected.

Start positions are the last fix before check-in and the fixes of the
START_LOOKBACK after it: trackers often report the parked car only minutes
after the parking was started, so one fix alone may lie on the road before.

Without CarPlay the user is asked once when 2 (start distance) holds, the
activity is Automotive and the user was at the car in the last NEAR_WINDOW.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
import math
from typing import Any

from homeassistant.const import ATTR_LATITUDE, ATTR_LONGITUDE
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .api import ParksterError
from .const import (
    AUTOSTOP_ASK,
    AUTOSTOP_AUTO,
    AUTOSTOP_OFF,
    CONF_ACTIVITY_SENSOR,
    CONF_AUDIO_SENSOR,
    CONF_AUTOSTOP,
    CONF_DRIVE_DISTANCE,
    CONF_NEAR_DISTANCE,
    CONF_NOTIFY_SERVICE,
    CONF_TRACKER,
    DEFAULT_DRIVE_DISTANCE,
    DEFAULT_NEAR_DISTANCE,
)
from .coordinator import ParksterConfigEntry, ParksterCoordinator, ms_to_datetime
from .notifier import ACTION_STOP

_LOGGER = logging.getLogger(__name__)

CARPLAY = "carplay"
AUTOMOTIVE = "automotive"
MAX_ACCURACY = 100  # metres
MIN_SPEED = 4.0  # m/s, about 14 km/h; walking is about 1.4
NEAR_WINDOW = timedelta(minutes=15)
START_LOOKBACK = timedelta(minutes=10)
# Fired by an iOS Shortcuts automation ("When CarPlay connects/disconnects"
# -> Home Assistant "Fire Event"), data {"connected": true|false}. The audio
# output sensor alone misses CarPlay when no sound is playing.
EVENT_CARPLAY = "parkster_carplay"
# A reconnect within this time counts as the same CarPlay session.
RECONNECT_GRACE = timedelta(minutes=5)
MOVE_AFTER_CARPLAY = 100  # metres

Position = tuple[float, float]

_TEXT = {
    "de": {
        "stopped_title": "Parken automatisch beendet",
        "stopped": "{zone}: beendet um {time} Uhr, Kosten {cost}",
        "ask_title": "Fährst du los?",
        "ask": "Parken in {zone} läuft noch. Jetzt beenden?",
        "stop": "Parken beenden",
        "failed": "Parkster: automatisches Beenden fehlgeschlagen",
    },
    "en": {
        "stopped_title": "Parking stopped automatically",
        "stopped": "{zone}: stopped at {time}, cost {cost}",
        "ask_title": "Driving off?",
        "ask": "Parking in {zone} is still running. Stop it now?",
        "stop": "Stop parking",
        "failed": "Parkster: automatic stop failed",
    },
}


def distance_m(a: Position, b: Position) -> float:
    """Great-circle distance in metres."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371000 * math.asin(math.sqrt(h))


def fix(state: State | None) -> Position | None:
    """Position of a tracker state if it is accurate enough."""
    if state is None:
        return None
    lat = state.attributes.get(ATTR_LATITUDE)
    lon = state.attributes.get(ATTR_LONGITUDE)
    acc = state.attributes.get("gps_accuracy", 0) or 0
    if lat is None or lon is None or acc > MAX_ACCURACY:
        return None
    return (float(lat), float(lon))


def start_fixes(states: list[State], when: datetime) -> list[Position]:
    """Last accurate position before `when` and the distinct ones after it."""
    before: Position | None = None
    after: list[Position] = []
    for state in states:
        pos = fix(state)
        if pos is None:
            continue
        if state.last_updated <= when:
            before = pos
        elif pos != before and pos not in after:
            after.append(pos)
    return ([before] if before is not None else []) + after


async def positions_at(
    hass: HomeAssistant, entity_id: str, when: datetime
) -> list[Position]:
    """Tracker positions around `when` (see start_fixes), from the recorder."""
    try:
        from homeassistant.components.recorder import get_instance, history  # noqa: PLC0415
    except ImportError:
        return []
    if "recorder" not in hass.config.components:
        return []

    def _query() -> list[State]:
        states = history.state_changes_during_period(
            hass,
            when - START_LOOKBACK,
            min(when + START_LOOKBACK, dt_util.utcnow()),
            entity_id,
            include_start_time_state=True,
        )
        return states.get(entity_id, [])

    states = await get_instance(hass).async_add_executor_job(_query)
    return start_fixes(states, when)


class ParksterAutoStop:
    """Watches phone sensors while a parking runs."""

    def __init__(
        self, hass: HomeAssistant, entry: ParksterConfigEntry, coordinator: ParksterCoordinator
    ) -> None:
        opts = entry.options
        self.hass = hass
        self.entry = entry
        self.coordinator = coordinator
        self.mode: str = opts.get(CONF_AUTOSTOP, AUTOSTOP_OFF)
        self.tracker: str = opts.get(CONF_TRACKER, "")
        self.audio: str = opts.get(CONF_AUDIO_SENSOR, "")
        self.activity: str = opts.get(CONF_ACTIVITY_SENSOR, "")
        self.service: str = opts.get(CONF_NOTIFY_SERVICE, "")
        self.near = float(opts.get(CONF_NEAR_DISTANCE, DEFAULT_NEAR_DISTANCE))
        self.drive = float(opts.get(CONF_DRIVE_DISTANCE, DEFAULT_DRIVE_DISTANCE))
        lang = "de" if hass.config.language.startswith("de") else "en"
        self._t = _TEXT[lang]
        self._reset(None)

    def _reset(self, parking_id: Any) -> None:
        self._parking_id = parking_id
        self._started: datetime | None = None
        self._anchors: list[Position] = []
        self._last_near: datetime | None = None
        # Whether the last new accurate fix was near a start position.
        self._near = False
        self._last_pos: Position | None = None
        self._carplay_since: datetime | None = None
        self._carplay_via_event = False
        self._carplay_lost: tuple[datetime, datetime] | None = None
        # First fix after CarPlay connected; driving off counts only once the
        # phone has moved MOVE_AFTER_CARPLAY from it (sitting in the car is not
        # driving, and iOS reports Automotive as soon as CarPlay connects).
        self._carplay_pos: Position | None = None
        self._done = False  # stopped
        self._asked = False

    @callback
    def async_start(self) -> None:
        if self.mode == AUTOSTOP_OFF or not self.tracker:
            return
        self.entry.async_on_unload(self.coordinator.async_add_listener(self._on_data))
        self.entry.async_on_unload(
            self.hass.bus.async_listen(EVENT_CARPLAY, self._on_carplay_event)
        )
        entities = [e for e in (self.tracker, self.audio, self.activity) if e]
        self.entry.async_on_unload(
            async_track_state_change_event(self.hass, entities, self._on_state)
        )
        self._on_data()

    # --- parking lifecycle -------------------------------------------------

    @callback
    def _on_data(self) -> None:
        parking = self.coordinator.data.current if self.coordinator.data else None
        parking_id = parking.get("id") if parking else None
        if parking_id == self._parking_id:
            return
        self._reset(parking_id)
        if parking is not None:
            self.hass.async_create_task(self._init_start(parking))

    async def _init_start(self, parking: dict[str, Any]) -> None:
        started = ms_to_datetime(parking.get("checkInTime")) or dt_util.utcnow()
        current = fix(self.hass.states.get(self.tracker))
        anchors: list[Position] = []
        if dt_util.utcnow() - started < timedelta(minutes=3) and current is not None:
            anchors = [current]
        if not anchors:
            anchors = await positions_at(self.hass, self.tracker, started)
        if not anchors:
            zone = parking.get("parkingZone") or {}
            if zone.get("latitude") is not None and zone.get("longitude") is not None:
                anchors = [(float(zone["latitude"]), float(zone["longitude"]))]
        if parking.get("id") != self._parking_id:
            return
        self._started = started
        self._anchors = anchors
        self._last_near = started if anchors else None
        self._last_pos = current
        self._near = current is not None and self._is_near(current)
        _LOGGER.debug("Parking %s start positions %s", self._parking_id, anchors)

    # --- sensor updates ----------------------------------------------------

    @callback
    def _on_state(self, event: Event[EventStateChangedData]) -> None:
        if self._parking_id is None or self._done:
            return
        now = dt_util.utcnow()
        entity_id = event.data["entity_id"]
        new = event.data["new_state"]

        if entity_id == self.audio:
            if self._is_carplay(new):
                self._set_carplay(True, now, via_event=False)
            elif not self._carplay_via_event:
                # The sensor often shows the speaker while CarPlay is
                # connected, so it only ends what it started itself.
                self._set_carplay(False, now, via_event=False)
        elif entity_id == self.tracker and self._anchors:
            self._on_fix(fix(new), now)

        self._evaluate(now)

    def _on_fix(self, pos: Position | None, now: datetime) -> None:
        # Trackers such as iCloud3 write the same fix again; only new ones count.
        if pos is None or pos == self._last_pos:
            return
        self._last_pos = pos
        if (
            self._started is not None
            and now <= self._started + START_LOOKBACK
            and pos not in self._anchors
        ):
            # Still arriving: the phone may report the parked car only now.
            self._anchors.append(pos)
        near = self._is_near(pos)
        if near or self._near:
            # The first fix after leaving the car still comes from the car: a
            # phone at rest reports nothing until it moves again.
            self._last_near = now
        self._near = near

    def _is_near(self, pos: Position) -> bool:
        return any(distance_m(a, pos) <= self.near for a in self._anchors)

    def _start_distance(self, pos: Position) -> float:
        return min(distance_m(a, pos) for a in self._anchors)

    @callback
    def _on_carplay_event(self, event: Event) -> None:
        """Event fired by an iOS Shortcuts automation on CarPlay (dis)connect."""
        connected = event.data.get("connected", True)
        if isinstance(connected, str):
            connected = connected.strip().lower() not in ("false", "0", "no", "off")
        if self._parking_id is None or self._done:
            return
        now = dt_util.utcnow()
        self._set_carplay(bool(connected), now, via_event=True)
        self._evaluate(now)

    def _set_carplay(self, connected: bool, now: datetime, *, via_event: bool) -> None:
        if connected:
            if self._carplay_since is None:
                lost = self._carplay_lost
                if lost is not None and now - lost[1] <= RECONNECT_GRACE:
                    # Short drop, e.g. phone unplugged: same drive as before.
                    self._carplay_since = lost[0]
                else:
                    self._carplay_since = now
                    self._carplay_pos = None
                    # A phone that stayed put reports no new fix: if its last
                    # known position is by the car, it has been there since.
                    if self._near:
                        self._last_near = now
                    self._request_location()
                    self._ask()
            self._carplay_lost = None
            self._carplay_via_event = self._carplay_via_event or via_event
        else:
            if self._carplay_since is not None:
                self._carplay_lost = (self._carplay_since, now)
            self._carplay_since = None
            self._carplay_via_event = False

    def _is_carplay(self, state: State | None) -> bool:
        return state is not None and state.state.lower() == CARPLAY

    def _moving(self, tracker: State | None) -> bool:
        speed = tracker.attributes.get("speed") if tracker else None
        if isinstance(speed, (int, float)) and speed >= MIN_SPEED:
            return True
        return self._automotive()

    def _automotive(self) -> bool:
        act = self.hass.states.get(self.activity) if self.activity else None
        return act is not None and act.state.lower() == AUTOMOTIVE

    @callback
    def _evaluate(self, now: datetime) -> None:
        if not self._anchors:
            return
        tracker = self.hass.states.get(self.tracker)
        pos = fix(tracker)
        if pos is not None and self._carplay_since is not None and self._carplay_pos is None:
            self._carplay_pos = pos
        if pos is None or self._start_distance(pos) < self.drive:
            return
        if self._carplay_since is not None:
            # The question went out when CarPlay connected; only a stop is left.
            if self.mode != AUTOSTOP_AUTO or self._carplay_pos is None:
                return
            if distance_m(self._carplay_pos, pos) < MOVE_AFTER_CARPLAY:
                return
            if not self._moving(tracker):
                return
            if not self._was_at_car(self._carplay_since):
                return
            self._done = True
            self.hass.async_create_task(self._stop())
            return
        # CarPlay not reported (the audio sensor misses it while no sound
        # plays): ask once when driving off from the car is likely.
        if self._asked or not self._automotive() or not self._was_at_car(now):
            return
        self._ask()

    def _was_at_car(self, since: datetime) -> bool:
        return self._last_near is not None and self._last_near >= since - NEAR_WINDOW

    # --- actions -----------------------------------------------------------

    def _zone(self) -> str:
        parking = self.coordinator.data.current or {}
        return (parking.get("parkingZone") or {}).get("name") or "?"

    async def _stop(self) -> None:
        zone = self._zone()
        try:
            parking = await self.coordinator.async_stop(self._parking_id)
        except ParksterError as err:
            await self._notify(self._t["failed"], str(err), "error")
            return
        cost = parking.get("totalCost", parking.get("cost"))
        currency = (parking.get("currency") or {}).get("code") or ""
        cost_text = f"{cost} {currency}".strip() if cost is not None else "?"
        await self._notify(
            self._t["stopped_title"],
            self._t["stopped"].format(
                zone=zone,
                time=dt_util.now().strftime("%H:%M"),
                cost=cost_text,
            ),
            "autostop",
        )

    def _ask(self) -> None:
        self._asked = True
        data = {
            "actions": [
                {
                    "action": f"{ACTION_STOP}|{self.entry.entry_id}",
                    "title": self._t["stop"],
                    "destructive": True,
                }
            ]
        }
        self.hass.async_create_task(
            self._notify(
                self._t["ask_title"],
                self._t["ask"].format(zone=self._zone()),
                "autostop",
                data,
            )
        )

    def _request_location(self) -> None:
        if self.service:
            self.hass.async_create_task(
                self._call({"message": "request_location_update"})
            )

    async def _notify(
        self, title: str, message: str, tag: str, extra: dict[str, Any] | None = None
    ) -> None:
        if not self.service:
            _LOGGER.info("%s: %s", title, message)
            return
        data = {"tag": f"parkster_{tag}_{self.entry.entry_id}", **(extra or {})}
        await self._call({"title": title, "message": message, "data": data})

    async def _call(self, data: dict[str, Any]) -> None:
        try:
            await self.hass.services.async_call(
                "notify", self.service, data, blocking=True
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Could not notify %s: %s", self.service, err)
