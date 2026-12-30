"""Constants for AC Transit."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "ac_transit"

CONF_STOP = "stop"
CONF_ROUTE = "route"
SUBENTRY_STOP = "stop"

NEXT_BUSES = 5
PREVIOUS_BUSES = 2

# How often the live times are read, and the alerts.
UPDATE_INTERVAL = timedelta(seconds=60)
ALERTS_INTERVAL = timedelta(minutes=10)

# Live times are only read when a bus is due around now. The feed covers every
# AC Transit bus, so reading it all night would be a waste.
LIVE_AHEAD = timedelta(hours=2)
LIVE_BEHIND = timedelta(hours=1)

# A live feed older than this is ignored.
FEED_MAX_AGE = timedelta(minutes=5)

# How old the timetable file may get, and how often to look at its age.
# A failed download is tried again at the next look.
TIMETABLE_MAX_AGE = timedelta(hours=12)
TIMETABLE_CHECK = timedelta(hours=1)
