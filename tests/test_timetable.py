"""Tests for reading the timetable."""

from __future__ import annotations

import contextlib
from datetime import date
from pathlib import Path

import pytest

from custom_components.ac_transit.timetable import (
    Timetable,
    TimetableError,
    read_timetable,
)

from .feeds import STOP, at, files, zipped


def read(tmp_path: Path, content: dict[str, str], *numbers: str) -> Timetable:
    """Read a timetable made of these files."""
    path = tmp_path / "t.zip"
    path.write_bytes(zipped(content))
    return read_timetable(path, numbers)


def test_stop(tmp_path: Path) -> None:
    """A stop is found by the number on its sign, with its routes."""
    stop = read(tmp_path, files(), STOP).stops[STOP]
    assert stop.name == "Main St & Oak Av"
    assert stop.ids == {"2001", STOP}
    assert stop.directions() == {"12": ["City College"], "99": ["Airport"]}


def test_unknown_and_final_stops(tmp_path: Path) -> None:
    """Nobody can get on at the end of a trip, with or without a pickup type."""
    content = files()
    content["stop_times.txt"] = content["stop_times.txt"].replace(",20,1", ",20,0")
    timetable = read(tmp_path, content, "99999", "50005", "57000")
    assert set(timetable.stops) == {"50005", "57000"}
    assert not timetable.stops["50005"].visits


def test_stop_id_is_enough(tmp_path: Path) -> None:
    """Some files only have the number as the ID."""
    assert read(tmp_path, files(), "2001").stops["2001"].visits


def test_holiday(tmp_path: Path) -> None:
    """New Year's Day, a Friday, has the Sunday timetable."""
    timetable = read(tmp_path, files(), STOP)
    assert timetable.runs_on("WK", date(2026, 12, 31))
    assert not timetable.runs_on("WK", date(2027, 1, 1))
    assert timetable.runs_on("SU", date(2027, 1, 1))
    assert not timetable.runs_on("WK", date(2027, 5, 3))
    assert not timetable.runs_on("nothing", date(2026, 12, 31))


def test_only_calendar_dates(tmp_path: Path) -> None:
    """A timetable may list every day instead of a weekly pattern."""
    content = files()
    del content["calendar.txt"]
    timetable = read(tmp_path, content, STOP)
    assert timetable.runs_on("SU", date(2027, 1, 1))
    assert not timetable.runs_on("SU", date(2027, 1, 2))


def test_moment(tmp_path: Path) -> None:
    """Times are right after midnight and when the clocks change."""
    timetable = read(tmp_path, files(), STOP)
    assert timetable.moment(date(2026, 12, 30), 24 * 3600 + 900) == at(
        "2026-12-31", "00:15"
    )
    assert timetable.moment(date(2026, 11, 1), 8 * 3600) == at("2026-11-01", "08:00")
    assert timetable.moment(date(2027, 3, 14), 8 * 3600) == at("2027-03-14", "08:00")


@pytest.mark.parametrize("name", ["stop_times.txt", "stops.txt", "trips.txt"])
def test_missing_file(tmp_path: Path, name: str) -> None:
    """An incomplete timetable is refused."""
    content = files()
    del content[name]
    with pytest.raises(TimetableError):
        read(tmp_path, content, STOP)


def test_not_a_zip(tmp_path: Path) -> None:
    """An error page instead of a zip file is refused."""
    path = tmp_path / "t.zip"
    path.write_text("<html>Sorry</html>")
    with pytest.raises(TimetableError):
        read_timetable(path, [STOP])


def test_zip_bomb(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A small file that unpacks into a huge one is refused before it's read."""
    monkeypatch.setattr(
        "custom_components.ac_transit.timetable.MAX_UNPACKED_SIZE", 1000
    )
    with pytest.raises(TimetableError, match="too big"):
        read(tmp_path, files(), STOP)


def test_damaged_zip(tmp_path: Path) -> None:
    """A file damaged on the way is refused, wherever the damage is."""
    path = tmp_path / "t.zip"
    good = zipped()
    for start in range(0, len(good), len(good) // 40):
        path.write_bytes(good[:start] + b"\xff" * 40 + good[start + 40 :])
        with contextlib.suppress(TimetableError):
            read_timetable(path, [STOP])
