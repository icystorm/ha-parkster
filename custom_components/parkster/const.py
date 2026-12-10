"""Constants for the Parkster integration."""

from datetime import timedelta

DOMAIN = "parkster"

BASE_URL = "https://api.parkster.se/api/mobile/v2"

# Values the mobile app sends with every request. The server is believed to
# accept older versions (other clients use 321, 626 and 725), so the app
# version can be overridden in the options.
CONF_APP_VERSION = "app_version"
DEFAULT_APP_VERSION = "725"
PLATFORM = "android"
PLATFORM_VERSION = "36"
LOCALE = "sv_SE"

# Polling is kept low on purpose: every poll is a full login. While a parking
# runs, the next poll is scheduled shortly after its planned end instead of
# polling every minute; the remaining time is counted down locally.
CONF_SCAN_INTERVAL = "scan_interval"
DEFAULT_SCAN_INTERVAL = 15  # minutes

# Minutes added by the extend button and by extend_parking without duration.
CONF_EXTEND_MINUTES = "extend_minutes"
DEFAULT_EXTEND_MINUTES = 15
MIN_SCAN_INTERVAL = timedelta(minutes=1)
END_GRACE = timedelta(seconds=30)

# Radius in metres used when looking up a zone code around a position.
ZONE_SEARCH_RADIUS = 2000

# notify service (without "notify.") of the phone that gets the Live Activity
# and the push with buttons; empty = off.
CONF_NOTIFY_SERVICE = "notify_service"
CONF_NOTIFY_ENABLED = "notify_enabled"

# Stop the parking when the user drives away (see autostop.py).
CONF_AUTOSTOP = "autostop"
AUTOSTOP_OFF = "off"
AUTOSTOP_ASK = "ask"
AUTOSTOP_AUTO = "auto"
CONF_TRACKER = "tracker"
CONF_AUDIO_SENSOR = "audio_sensor"
CONF_ACTIVITY_SENSOR = "activity_sensor"
CONF_NEAR_DISTANCE = "near_distance"
DEFAULT_NEAR_DISTANCE = 200  # metres
CONF_DRIVE_DISTANCE = "drive_distance"
DEFAULT_DRIVE_DISTANCE = 300  # metres
