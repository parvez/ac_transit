"""What to look at when the times seem wrong. Never includes the token."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import ACTransitConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ACTransitConfigEntry
) -> dict[str, Any]:
    """Return how the timetable and the live feed fit together."""
    coordinator = entry.runtime_data
    timetable = coordinator.timetable
    feed = coordinator.feed
    stops = []
    for subentry_id, number in coordinator.numbers.items():
        tracker = coordinator.trackers[subentry_id]
        stop = timetable.stops.get(number) if timetable else None
        visits = tracker.visits(stop) if stop else []
        trip_ids = {visit.trip_id for visit in visits}
        stops.append(
            {
                "stop": number,
                "route": tracker.route,
                "ids": sorted(stop.ids) if stop else None,
                "trips_in_timetable": len(trip_ids),
                "trips_in_live_feed": sum(t.trip_id in trip_ids for t in feed.trips)
                if feed
                else None,
                "sample_trip_ids": sorted(trip_ids)[:5],
                "remembered": tracker.dump(),
            }
        )
    return {
        "live_times": coordinator.live_status,
        "feed_created": feed.created.isoformat() if feed and feed.created else None,
        "feed_trips": feed.total if feed else None,
        # Buses at these stops that aren't in the timetable: normally very few.
        "unknown_trip_ids": sorted(
            {trip.trip_id for trip in feed.trips}
            - {
                visit.trip_id
                for stop in (timetable.stops.values() if timetable else ())
                for visit in stop.visits
            }
        )[:20]
        if feed
        else None,
        "buses_on_the_map": len(coordinator.buses),
        "stops": stops,
    }
