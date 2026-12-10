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

## Actions

| Action | What it does |
| --- | --- |
| `parkster.start_parking` | Starts a short-term parking. Needs `zone_code` (from the sign) or `zone_id`, and `duration` in minutes. `license_plate` is needed when the account has several cars. The zone code is looked up in your favourites, then around home (or `latitude`/`longitude`), then by text search. **Costs money.** |
| `parkster.extend_parking` | Adds `duration` minutes to the running parking. **Costs money.** |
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
