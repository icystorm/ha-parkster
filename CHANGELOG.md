# Changelog

## 0.5.2

- Stop parking when driving off: the integration now keeps several start positions, the last location before the parking started and the locations of the 10 minutes after it. Before, it kept only one, which could still be on the road hundreds of metres from the car, so driving off was never detected.
- The first new location after leaving the car counts as "at the car". A phone that rests by the car reports nothing new until it moves again.

## 0.5.1

- Stop parking when driving off: if the phone's last known position is by the car when CarPlay connects, you count as having been at the car, even if that position is older than 15 minutes. A phone that stays put indoors often reports no new location for a long time.

## 0.5.0

- The question with a Stop button now comes every time CarPlay connects while a parking runs, not only after driving off. A reconnect within 5 minutes asks nothing.
- *Automatic* still stops the parking by itself once you have driven off; the stop notification replaces the question.

## 0.4.7

- Stop parking when driving off: nothing happens until the phone has moved at least 100 m from where it was when CarPlay connected. iOS reports Automotive as soon as CarPlay connects, which triggered the question while still parked.

## 0.4.6

- Stop parking when driving off: when the parking is found after it started (e.g. after a restart), the start position is the tracker fix closest in time to check-in instead of the last one before it. The last fix before check-in was often still from the approach drive.

## 0.4.5

- A CarPlay reconnect within 5 minutes (e.g. phone briefly unplugged) counts as the same drive, so stopping automatically still works.

## 0.4.4

- CarPlay can now be reported by an iOS Shortcuts automation firing the event `parkster_carplay` (data `{"connected": true}` or `false`). The audio output sensor shows CarPlay only while sound plays and is now optional. See the README for the setup.

## 0.4.3

- Stop parking when driving off: if the phone does not report CarPlay but the activity is Automotive, you were at the car in the last 15 minutes and are now past the "driven off" distance, you get the question with a Stop button. Without CarPlay the parking is never stopped automatically.

## 0.4.2

- Extending respects the zone's maximum parking time: the extension is shortened to what is still allowed, and the notification's extend button shows the actual minutes or disappears once the maximum is reached.
- Parkings Parkster marks as not changeable are no longer extended.
- Fix: after extending, the parking briefly appeared twice with incomplete data until the next poll.

## 0.4.1

- Fix: extending a parking set its total duration to the extension (e.g. 15 minutes) instead of adding the minutes. Parkster's API expects the new total duration since check-in.

## 0.4.0

- Optional: stop the parking when you drive off with CarPlay connected. "Ask" sends a notification with a Stop button, "Automatic" stops by itself if you were at the car shortly before CarPlay connected. Off by default; set it up in the options.

## 0.3.1

- Live Activity shows zone and license plate in the title; the countdown replaces the message line on iOS, so they were hidden before.

## 0.3.0

- Live Activity on the iPhone while a parking runs: countdown of the remaining time, end time, zone and license plate.
- Notification with "+15 min" and "Stop parking" buttons alongside the Live Activity. Live Activities themselves cannot have buttons.
- New options: which iPhone gets the Live Activity and notification, an on/off switch for both, and how many minutes "Extend" adds (default 15).
- New buttons "Stop parking" and "Extend parking" for dashboards.
- `parkster.extend_parking` without `duration` uses the extension from the options.

## 0.2.3

- Release notes now show in Home Assistant's update dialog.
- Version numbers without the "v" prefix (0.2.3 instead of v0.2.3).

## 0.2.2

- Logo also shown in the top right of the integration page.

## 0.2.1

- Parkster logo as the integration icon.

## 0.2.0

- Matched the live Parkster response: saved zones are called "favorites" there.
- New sensor "Favorite zones" with zone code and city.
- New diagnostic sensor "Account blocked".
- "Start parking" finds favourites directly by zone code.
- Payment account selectable by type: `private` or `at_work`; private is the default.

## 0.1.0

- First version: sensors for parking status, zone, car, cost, remaining time, long-term parkings and cars.
- Sign in with email or phone number and password.
- Actions: start, extend and stop parking, estimate cost.
- Polls only every 15 minutes and shortly after a parking ends; the remaining time counts down locally.
