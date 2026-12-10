"""Live Activity and actionable push on the chosen phone while a parking runs."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .api import ParksterError
from .const import CONF_NOTIFY_ENABLED, CONF_NOTIFY_SERVICE
from .coordinator import (
    ParksterConfigEntry,
    ParksterCoordinator,
    extension_room,
    ms_to_datetime,
)

_LOGGER = logging.getLogger(__name__)

EVENT_ACTION = "mobile_app_notification_action"
ACTION_STOP = "PARKSTER_STOP"
ACTION_EXTEND = "PARKSTER_EXTEND"
COLOR = "#00a13a"

_TEXT = {
    "de": {
        "title": "Parken",
        "until": "bis {}",
        "running": "Parken läuft bis {} Uhr",
        "stop": "Parken beenden",
        "extend": "+{} min",
        "stopped": "Parken beendet",
        "failed": "Parkster: Aktion fehlgeschlagen",
    },
    "en": {
        "title": "Parking",
        "until": "until {}",
        "running": "Parking until {}",
        "stop": "Stop parking",
        "extend": "+{} min",
        "stopped": "Parking stopped",
        "failed": "Parkster: action failed",
    },
}


class ParksterNotifier:
    """Mirrors the current parking to a mobile_app notify service."""

    def __init__(
        self, hass: HomeAssistant, entry: ParksterConfigEntry, coordinator: ParksterCoordinator
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.coordinator = coordinator
        enabled = entry.options.get(CONF_NOTIFY_ENABLED, True)
        self.service: str = entry.options.get(CONF_NOTIFY_SERVICE, "") if enabled else ""
        self._live_tag = f"parkster_live_{entry.entry_id}"
        self._push_tag = f"parkster_push_{entry.entry_id}"
        # (parking id, end) of what the phone currently shows; None = nothing.
        self._shown: tuple[Any, Any] | None = None
        lang = "de" if hass.config.language.startswith("de") else "en"
        self._t = _TEXT[lang]

    @callback
    def async_start(self) -> None:
        """Listen to data updates and to button taps on the phone."""
        if not self.service:
            return
        self.entry.async_on_unload(self.coordinator.async_add_listener(self._update))
        self.entry.async_on_unload(
            self.hass.bus.async_listen(EVENT_ACTION, self._handle_action)
        )
        self._update()

    def _notify(self, data: dict[str, Any]) -> None:
        self.hass.async_create_task(self._send(data))

    async def _send(self, data: dict[str, Any]) -> None:
        try:
            await self.hass.services.async_call(
                "notify", self.service, data, blocking=True
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Could not notify %s: %s", self.service, err)

    @callback
    def _update(self) -> None:
        if not self.coordinator.last_update_success:
            return
        parking = self.coordinator.data.current
        if parking is None:
            if self._shown is not None:
                self._clear()
            return
        end = ms_to_datetime(parking.get("timeoutTime"))
        key = (parking.get("id"), parking.get("timeoutTime"))
        if end is None or key == self._shown:
            return
        first = self._shown is None or self._shown[0] != key[0]
        self._shown = key
        self._show(parking, end, first)

    def _show(self, parking: dict[str, Any], end, first: bool) -> None:
        t = self._t
        zone = (parking.get("parkingZone") or {}).get("name") or ""
        plate = (parking.get("car") or {}).get("licenseNbr") or ""
        end_text = dt_util.as_local(end).strftime("%H:%M")
        body = " · ".join(x for x in (zone, plate) if x)
        url = f"/config/integrations/integration/{self.entry.domain}"
        # With a chronometer the Live Activity shows the countdown in place of
        # the message, so zone and plate go into the title. The title cannot
        # change after the start, which is fine: zone and car stay the same.
        self._notify(
            {
                "title": body or t["title"],
                "message": t["running"].format(end_text),
                "data": {
                    "tag": self._live_tag,
                    "live_update": True,
                    "chronometer": True,
                    "when": int(end.timestamp()),
                    "critical_text": t["until"].format(end_text),
                    "notification_icon": "mdi:parking",
                    "notification_icon_color": COLOR,
                    "progress_bar_color": COLOR,
                    "url": url,
                },
            }
        )
        actions: list[dict[str, Any]] = []
        room = extension_room(parking)
        add = self.coordinator.extend_minutes
        if room is not None:
            add = min(add, room)
        if add > 0:
            actions.append(
                {
                    "action": f"{ACTION_EXTEND}|{self.entry.entry_id}",
                    "title": t["extend"].format(add),
                }
            )
        actions.append(
            {
                "action": f"{ACTION_STOP}|{self.entry.entry_id}",
                "title": t["stop"],
                "destructive": True,
            }
        )
        push_data: dict[str, Any] = {
            "tag": self._push_tag,
            "url": url,
            "actions": actions,
        }
        if not first:
            # Extensions replace the push quietly.
            push_data["push"] = {"interruption-level": "passive"}
        self._notify(
            {
                "title": t["running"].format(end_text),
                "message": body,
                "data": push_data,
            }
        )

    def _clear(self) -> None:
        self._shown = None
        for tag in (self._live_tag, self._push_tag):
            self._notify({"message": "clear_notification", "data": {"tag": tag}})

    async def _handle_action(self, event: Event) -> None:
        action = event.data.get("action")
        if not isinstance(action, str) or "|" not in action:
            return
        name, entry_id = action.split("|", 1)
        if entry_id != self.entry.entry_id or name not in (ACTION_STOP, ACTION_EXTEND):
            return
        parking = self.coordinator.data.current
        if parking is None:
            self._clear()
            return
        try:
            if name == ACTION_STOP:
                await self.coordinator.async_stop(parking["id"])
            else:
                await self.coordinator.async_extend(
                    parking["id"], self.coordinator.extend_minutes
                )
        except ParksterError as err:
            await self._send(
                {
                    "title": self._t["failed"],
                    "message": str(err),
                    "data": {"tag": f"parkster_error_{self.entry.entry_id}"},
                }
            )
