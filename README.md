# Parkster for Home Assistant

Unofficial custom integration for [Parkster](https://www.parkster.se). It reads your account through the same API the Parkster mobile app uses.

> **Warning:** Parkster offers no public API. This integration uses the app's unofficial interface, which can change without notice. Parkster's terms of service forbid access through interfaces they do not provide, so use it at your own risk.

## Installation

Home Assistant 2026.11 and later (HACS is built in as the Marketplace):

1. *Settings → Marketplace → Add via link*, paste `https://github.com/icystorm/ha-parkster`.
2. Install *Parkster* and restart Home Assistant.
3. *Settings → Devices & services → Add integration → Parkster*. Sign in as in the Parkster app, with email or phone number and password. Accounts that only sign in with BankID or SMS will not work.

On older versions with standalone HACS: HACS → three-dot menu → *Custom repositories* → add the URL as an *Integration*.

## Entities

| Entity | Description |
| --- | --- |
| `binary_sensor.parkster_parking_active` | On while a short-term parking is running |
| `sensor.parkster_parking_start` / `_parking_end` | Start and planned end (timestamps) |
| `sensor.parkster_remaining_time` | Minutes left |
| `sensor.parkster_parking_zone` | Zone name; zone code, city and coordinates as attributes |
| `sensor.parkster_parked_car` | License plate of the parked car |
| `sensor.parkster_parking_cost` | Current cost |
| `sensor.parkster_long_term_parkings` | Number of long-term/resident parkings |
| `sensor.parkster_cars` | Number of saved cars, list as attribute |
| `sensor.parkster_favorite_zones` | Saved zones with zone code and city |
| `binary_sensor.parkster_account_blocked` | On if Parkster reports the account as blocked (diagnostic) |

If several parkings run at once, the sensors show the one that ends first. The zone sensor lists all of them in its `parkings` attribute.

## Live Activity on the iPhone

In the integration's options, pick the iPhone (any `notify.mobile_app_*` device). While a parking runs, that phone shows a Live Activity with the remaining time counting down, the end time, zone and license plate, plus a notification with **+N min** and **Stop parking** buttons. Live Activities cannot carry buttons themselves, so the buttons live in the notification. Both disappear when the parking ends. Requires the Home Assistant Companion App with Live Activity support (iOS 17.2+). The switch in the options turns both off.

Note: a parking started in the Parkster app shows up at the next poll, so the Live Activity can appear up to one polling interval late.

## Stop parking when driving off

Optional, off by default. Needs an iPhone with the Companion app and CarPlay. In the options, pick the phone's `device_tracker` and its *Activity* sensor; the *Audio Output* sensor is optional.

**Question on CarPlay.** Every time CarPlay connects while a parking runs, you get a notification with a Stop button (*Ask* and *Automatic*). A reconnect within 5 minutes counts as the same drive and asks nothing.

**Automatic stop.** With *Automatic*, the parking is also stopped when all of these hold:

- CarPlay is connected (Shortcuts event or audio output sensor),
- an accurate location (at most 100 m uncertainty) is at least the "driven off" distance (default 300 m) from every start position and at least 100 m from where CarPlay connected,
- the phone moves at car speed (at least 4 m/s) or the activity is Automotive,
- the phone was at the car at most 15 minutes before CarPlay connected: a location within the "at the car" distance (default 200 m) of a start position, or the first new location after one. A phone that rests by the car often reports nothing new until it moves, so its last known position counts as well.

Sitting in the parked car or walking to it and away again does not count. The start positions are the phone's last location before the parking started and its locations in the 10 minutes after (from the recorder), or the zone's position if none is known. The phone often reports the parked car only minutes after the parking started, so the last location before it may still be on the road.

**Without CarPlay.** If CarPlay is not reported, you are asked once when an accurate location is at least the "driven off" distance from every start position, the activity is Automotive, and the phone was at the car in the last 15 minutes. It is never stopped automatically without CarPlay.

### Setup

1. Open the integration's options and set *Stop parking when driving off* to *Ask* or *Automatic*. Start with *Ask* until you have seen it trigger reliably.
2. Pick the phone's entities from the Companion app:
   - Phone location: `device_tracker.<phone>`
   - Activity sensor: `sensor.<phone>_activity`
   - Audio output sensor (optional): `sensor.<phone>_audio_output`. It reports `CarPlay` only while sound plays over CarPlay, so it is not enough on its own.
3. In the Shortcuts app, create two personal automations, each set to *Run Immediately*, with the Home Assistant action *Fire Event*:
   - *CarPlay* → *Connects*: event `parkster_carplay`, event data `{"connected": true}`
   - *CarPlay* → *Disconnects*: event `parkster_carplay`, event data `{"connected": false}`

   Add the Home Assistant action *Update Sensors* after *Fire Event* in the first automation, so the location arrives quickly too.

## Buttons

`button.parkster_stop_parking` and `button.parkster_extend_parking` act on the running parking and are unavailable when none runs. The extension length is set in the options.

## Actions

| Action | What it does |
| --- | --- |
| `parkster.start_parking` | Starts a short-term parking. Needs `zone_code` (from the sign) or `zone_id`, and `duration` in minutes. `license_plate` is needed when the account has several cars. The zone code is looked up in your favourites, then around home (or `latitude`/`longitude`), then by text search. **Costs money.** |
| `parkster.extend_parking` | Adds `duration` minutes (default: the extension set in the options) to the running parking. **Costs money.** |
| `parkster.stop_parking` | Ends the running parking. |
| `parkster.estimate_cost` | Returns the probable cost without parking. |

`payment_account_id` takes a full ID (`PRIVATE:123`) or a type (`private`, `at_work`); the default is the private account. `parking_id` is only needed when several parkings run. All actions except `estimate_cost` can also return the resulting parking.

Example: a reminder 15 minutes before the parking ends.

```yaml
triggers:
  - trigger: time
    at:
      entity_id: sensor.parkster_parking_end
      offset: "-00:15:00"
actions:
  - action: notify.mobile_app_your_phone
    data:
      message: "Parking ends in 15 minutes ({{ states('sensor.parkster_parking_zone') }})"
```

## Polling

Every poll is a full login, so the integration polls as little as possible: every 15 minutes by default (5 to 120, set in the options). While a parking runs, the next poll happens 30 seconds after its planned end; the remaining time counts down locally. Actions update the entities from Parkster's answer without an extra poll. A parking started in the app shows up at the next poll.

## Development

```bash
pip install -r requirements_test.txt
pytest
```
