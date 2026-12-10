# Parkster for Home Assistant

Unofficial custom integration for [Parkster](https://www.parkster.se). It reads your account through the same API the Parkster mobile app uses.

> **Warning:** Parkster offers no public API. This integration uses the app's unofficial interface, which can change without notice. Parkster's terms of service forbid access through interfaces they do not provide, so use it at your own risk.

## Installation

1. HACS → three-dot menu → *Custom repositories* → add this repository as an *Integration*.
2. Install *Parkster* and restart Home Assistant.
3. *Settings → Devices & services → Add integration → Parkster*. Sign in with the email and password of your Parkster account. Accounts that only sign in with BankID or SMS will not work.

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

If several parkings run at once, the sensors show the one that ends first. The zone sensor lists all of them in its `parkings` attribute.

The account is polled every 5 minutes, and every minute while a parking is running.

## Development

```bash
pip install -r requirements_test.txt
pytest
```
