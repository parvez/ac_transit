"""Tests for feeds with values that make no sense."""

from __future__ import annotations

from google.transit import gtfs_realtime_pb2 as gtfs
import pytest

from custom_components.ac_transit.live import (
    MAX_ALERTS,
    MAX_TEXT,
    FeedError,
    read_alerts,
    read_trip_updates,
    read_vehicles,
)

from .feeds import vehicles

IMPOSSIBLE = 2**62


def _feed() -> gtfs.FeedMessage:
    feed = gtfs.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    return feed


def test_impossible_times() -> None:
    """A time no calendar has is an error the integration expects."""
    feed = _feed()
    feed.header.timestamp = IMPOSSIBLE
    with pytest.raises(FeedError):
        read_trip_updates(feed.SerializeToString(), (), ())

    feed = _feed()
    item = feed.entity.add(id="1").vehicle
    item.trip.trip_id = "T"
    item.position.latitude = item.position.longitude = 1
    item.timestamp = IMPOSSIBLE
    with pytest.raises(FeedError):
        read_vehicles(feed.SerializeToString(), {"T"})


@pytest.mark.parametrize("place", [(91, 0), (1, 181), (float("nan"), 1), (0, 0)])
def test_impossible_places(place: tuple[float, float]) -> None:
    """A bus that can't be on a map isn't put on it."""
    assert not read_vehicles(vehicles({"id": "1", "trip": "T", "at": place}), {"T"})


def test_too_many_alerts() -> None:
    """A flood of alerts doesn't reach the dashboard."""
    feed = _feed()
    for number in range(MAX_ALERTS + 5):
        alert = feed.entity.add(id=str(number)).alert
        alert.header_text.translation.add(text="x" * (MAX_TEXT + 5))
    found = read_alerts(feed.SerializeToString())
    assert len(found) == MAX_ALERTS
    assert len(found[0].title) == MAX_TEXT
