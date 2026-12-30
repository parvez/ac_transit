"""Tests for the next and previous buses."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from custom_components.ac_transit.board import Board, StopTracker
from custom_components.ac_transit.live import read_trip_updates
from custom_components.ac_transit.timetable import Timetable, read_timetable

from .feeds import PACIFIC, STOP, at, updates, zipped

DAY = "2026-12-30"


class Follower:
    """Follows route 12 at the test stop."""

    def __init__(self, timetable: Timetable) -> None:
        self.timetable = timetable
        self.stop = timetable.stops[STOP]
        self.tracker = StopTracker("12")

    def look(
        self, now: datetime, *trips: dict[str, Any], feed: bool = True, **kwargs: Any
    ) -> Board:
        """Return the board, with these trips in the live feed."""
        live = None
        if feed:
            trip_ids = {visit.trip_id for visit in self.stop.visits}
            live = read_trip_updates(updates(now, *trips), trip_ids, self.stop.ids)
        return self.tracker.update(self.timetable, self.stop, now, live)


@pytest.fixture
def follower(tmp_path: Path) -> Follower:
    """A follower with the test timetable."""
    path = tmp_path / "t.zip"
    path.write_bytes(zipped())
    return Follower(read_timetable(path, [STOP]))


def bus(trip: str, when: Any, **kwargs: Any) -> dict[str, Any]:
    """Return a trip with a live time at the test stop."""
    return {"id": trip, "calls": [("2001", 5, when)], **kwargs}


def show(buses: Any) -> list[str]:
    """Write buses in short: time, and a letter if not from the timetable."""
    return [
        b.time.astimezone(PACIFIC).strftime("%a %H:%M")[4:]
        + ("C" if b.canceled else "L" if b.live else "")
        for b in buses
    ]


def test_timetable_only(follower: Follower) -> None:
    """Without live times the timetable is shown: five next, two previous."""
    board = follower.look(at(DAY, "12:54"), feed=False)
    assert show(board.upcoming) == ["13:08", "13:38", "14:08", "14:38", "15:08"]
    assert show(board.previous) == ["12:08", "12:38"]
    assert board.next.destination == "City College"


def test_every_route(follower: Follower) -> None:
    """Without a chosen route, all of them are shown."""
    follower.tracker.route = None
    board = follower.look(at(DAY, "11:50"), feed=False)
    assert [b.route for b in board.upcoming][:2] == ["99", "12"]


def test_night_into_holiday(follower: Follower) -> None:
    """The last bus leaves after midnight, then New Year's timetable starts."""
    board = follower.look(at("2026-12-31", "23:50"), feed=False)
    assert show(board.upcoming) == ["00:15", "08:20", "09:20", "10:20", "11:20"]
    assert show(board.previous) == ["23:08", "23:38"]


def test_early_morning(follower: Follower) -> None:
    """Before the first bus, the previous ones are yesterday's last."""
    board = follower.look(at(DAY, "05:00"), feed=False)
    assert show(board.previous) == ["23:38", "00:15"]


def test_late_bus(follower: Follower) -> None:
    """A late bus stays in the list after its timetable time."""
    late = bus("W1238", at(DAY, "12:57"))
    board = follower.look(at(DAY, "12:54"), late)
    assert show(board.upcoming)[:2] == ["12:57L", "13:08"]
    assert show(board.previous) == ["11:38", "12:08"]
    assert board.next.scheduled == at(DAY, "12:38")


def test_bus_leaves(follower: Follower) -> None:
    """When it leaves the feed, its last live time is remembered."""
    follower.look(at(DAY, "12:56"), bus("W1238", at(DAY, "12:57")))
    board = follower.look(at(DAY, "12:58"))
    assert show(board.previous) == ["12:08", "12:57L"]
    assert show(board.upcoming)[0] == "13:08"
    board = follower.look(at(DAY, "13:50"), feed=False)
    assert show(board.previous) == ["12:57L", "13:08", "13:38"][1:]


def test_bus_leaves_a_little_early(follower: Follower) -> None:
    """A bus that disappears just before its time has left."""
    follower.look(at(DAY, "13:06"), bus("W1308", at(DAY, "13:08")))
    board = follower.look(at(DAY, "13:07"))
    assert show(board.previous)[-1] == "13:07L"
    assert show(board.upcoming)[0] == "13:38"


def test_later_stops_only(follower: Follower) -> None:
    """A feed that only has the later stops means the bus has been here."""
    gone = {"id": "W1308", "calls": [("2005", 20, at(DAY, "13:30"))]}
    board = follower.look(at(DAY, "13:05"), gone)
    assert show(board.previous)[-1] == "13:05"
    assert show(board.upcoming)[0] == "13:38"


def test_live_time_disappears(follower: Follower) -> None:
    """A live time is kept for a few minutes, then the timetable counts."""
    follower.look(at(DAY, "12:54"), bus("W1308", at(DAY, "13:20")))
    assert show(follower.look(at(DAY, "12:58")).upcoming)[0] == "13:20L"
    assert show(follower.look(at(DAY, "13:00")).upcoming)[0] == "13:08"


def test_live_feed_down(follower: Follower) -> None:
    """Without a feed, a bus with a live time leaves at that time."""
    follower.look(at(DAY, "13:06"), bus("W1308", at(DAY, "13:10")))
    assert show(follower.look(at(DAY, "13:09"), feed=False).upcoming)[0] == "13:10L"
    assert show(follower.look(at(DAY, "13:11"), feed=False).previous)[-1] == "13:10L"


def test_back_in_the_feed(follower: Follower) -> None:
    """A bus thought to have left comes back if the feed says so."""
    follower.look(at(DAY, "13:07"), bus("W1308", at(DAY, "13:08")))
    assert show(follower.look(at(DAY, "13:09")).previous)[-1] == "13:08L"
    board = follower.look(at(DAY, "13:10"), bus("W1308", at(DAY, "13:12")))
    assert show(board.upcoming)[0] == "13:12L"


def test_canceled(follower: Follower) -> None:
    """A canceled bus is shown, isn't next, and never counts as a previous one."""
    gone = {"id": "W1308", "canceled": True}
    board = follower.look(at(DAY, "12:54"), gone)
    assert show(board.upcoming) == [
        "13:08C",
        "13:38",
        "14:08",
        "14:38",
        "15:08",
        "15:38",
    ]
    assert board.next.time == at(DAY, "13:38")
    assert show(follower.look(at(DAY, "13:10")).previous) == ["12:08", "12:38"]


def test_cancellation_withdrawn(follower: Follower) -> None:
    """A cancellation that disappears early doesn't last."""
    follower.look(at(DAY, "12:30"), {"id": "W1308", "canceled": True})
    assert show(follower.look(at(DAY, "12:37")).upcoming)[1] == "13:08"


def test_skipped_stop(follower: Follower) -> None:
    """A bus that skips the stop counts as canceled there."""
    board = follower.look(at(DAY, "12:54"), bus("W1308", "skipped"))
    assert show(board.upcoming)[0] == "13:08C"


@pytest.mark.parametrize(
    "trip",
    [
        bus("W1308", 240),
        {"id": "W1308", "calls": [("1000", 1, 240)]},
        {"id": "W1308", "delay": 240},
        {"id": "W1308", "calls": [("", 5, 240)]},
        {"id": "W1308", "calls": [("50001", None, 240)]},
    ],
    ids=["here", "earlier stop", "whole trip", "no stop ID", "no sequence"],
)
def test_delay(follower: Follower, trip: dict[str, Any]) -> None:
    """The feed may give a delay, here or further back, instead of a time."""
    assert show(follower.look(at(DAY, "12:54"), trip).upcoming)[0] == "13:12L"


def test_other_day(follower: Follower) -> None:
    """A live time is only for the day it's about."""
    trip = bus("W1308", at("2026-12-31", "13:15"), day="20261231")
    assert show(follower.look(at(DAY, "12:54"), trip).upcoming)[0] == "13:08"


def test_extra_bus(follower: Follower) -> None:
    """An extra bus that isn't in the timetable is shown, but not at its last stop."""
    calls = [("2001", 1, at(DAY, "13:01")), ("2005", 2, at(DAY, "13:40"))]
    extra = {"id": "E1", "extra": True, "calls": calls}
    other = {"id": "E2", "extra": True, "calls": calls[::-1]}
    board = follower.look(at(DAY, "12:54"), extra, other)
    assert show(board.upcoming)[:2] == ["13:01L", "13:08"]
    assert board.next.scheduled is None


def test_unknown_trip(follower: Follower) -> None:
    """Trips that don't match the timetable don't show up twice."""
    board = follower.look(at(DAY, "12:54"), bus("OTHER", at(DAY, "13:09")))
    assert show(board.upcoming)[:2] == ["13:08", "13:38"]


def test_restart(follower: Follower) -> None:
    """Previous buses are still known after a restart, and forgotten in time."""
    follower.look(at(DAY, "12:56"), bus("W1238", at(DAY, "12:57")))
    follower.look(at(DAY, "12:58"))
    saved = follower.tracker.dump()
    follower.tracker = StopTracker("12")
    follower.tracker.load(saved)
    board = follower.look(at(DAY, "12:59"), feed=False)
    assert show(board.previous) == ["12:08", "12:57L"]
    follower.look(at(DAY, "12:59") + timedelta(days=3), feed=False)
    assert not follower.tracker.memory


def test_wants_live(follower: Follower) -> None:
    """Live times aren't read in the middle of the night."""
    wants = follower.tracker.wants_live
    assert wants(follower.timetable, follower.stop, at(DAY, "12:54"))
    assert wants(follower.timetable, follower.stop, at(DAY, "00:50"))
    assert not wants(follower.timetable, follower.stop, at(DAY, "03:00"))
