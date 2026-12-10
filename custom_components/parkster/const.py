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

SCAN_INTERVAL_IDLE = timedelta(minutes=5)
SCAN_INTERVAL_PARKING = timedelta(minutes=1)
