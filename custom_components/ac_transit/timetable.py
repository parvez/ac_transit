"""Reading the published timetable, a GTFS zip file (https://gtfs.org)."""

from __future__ import annotations

from collections.abc import Collection, Iterator
from contextlib import contextmanager
import csv
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
import io
from math import cos, hypot, radians
from pathlib import Path
import re
import zipfile
import zlib
from zoneinfo import ZoneInfo

DEFAULT_TIME_ZONE = "America/Los_Angeles"
# Unpacked, the real files are a small part of this. More means a broken or
# hostile file that would use up the disk or memory.
MAX_UNPACKED_SIZE = 2 * 1024**3
# How many stops a search returns, and how many it looks at to find them: some
# can't be boarded.
MAX_FOUND = 20
MAX_CHECKED = 100
# How far from home a stop may be when nothing was searched for.
NEARBY_KM = 3
# Words that many stops have or that aren't on signs. They only decide which of
# two matches comes first.
_COMMON_WORDS = {
    "avenue": "av",
    "ave": "av",
    "av": "av",
    "street": "st",
    "st": "st",
    "boulevard": "blvd",
    "blvd": "blvd",
    "road": "rd",
    "rd": "rd",
    "drive": "dr",
    "dr": "dr",
    "lane": "ln",
    "ln": "ln",
    "court": "ct",
    "ct": "ct",
    "place": "pl",
    "pl": "pl",
    "parkway": "pkwy",
    "pkwy": "pkwy",
    "way": "way",
    "and": "",
    "at": "",
    "the": "",
    "near": "",
    "stop": "",
    "point": "",
    "bay": "bay",
    "key": "key",
}
_WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)


class TimetableError(Exception):
    """The timetable file can't be used."""


@dataclass(frozen=True, slots=True)
class Visit:
    """One trip calling at a stop, on every day its service runs."""

    trip_id: str
    service_id: str
    route: str
    destination: str
    # Counted from "noon minus 12 hours", so it can pass 24 hours.
    seconds: int
    sequence: int


@dataclass(slots=True)
class Stop:
    """A stop and the buses that can be boarded there."""

    number: str
    name: str
    # The numbers feeds may use for it.
    ids: frozenset[str]
    latitude: float | None = None
    longitude: float | None = None
    visits: list[Visit] = field(default_factory=list)

    def directions(self) -> dict[str, list[str]]:
        """Return the destinations of each route, the most served first."""
        counts: dict[str, dict[str, int]] = {}
        for visit in self.visits:
            route = counts.setdefault(visit.route, {})
            route[visit.destination] = route.get(visit.destination, 0) + 1
        return {
            route: sorted(served, key=lambda name: (-served[name], name))
            for route, served in sorted(counts.items())
        }


@dataclass(slots=True)
class Service:
    """The days a set of trips runs."""

    weekdays: frozenset[int] = frozenset()
    start: date = date.max
    end: date = date.min
    added: set[date] = field(default_factory=set)
    removed: set[date] = field(default_factory=set)

    def runs_on(self, day: date) -> bool:
        """Return whether it runs; holidays are in the added and removed days."""
        if day in self.added:
            return True
        if day in self.removed:
            return False
        return self.start <= day <= self.end and day.weekday() in self.weekdays


@dataclass(slots=True)
class Timetable:
    """The part of the timetable about some stops."""

    time_zone: ZoneInfo
    routes: dict[str, str]
    services: dict[str, Service]
    stops: dict[str, Stop]

    def runs_on(self, service_id: str, day: date) -> bool:
        """Return whether a service runs on a day."""
        service = self.services.get(service_id)
        return service is not None and service.runs_on(day)

    def moment(self, day: date, seconds: int) -> datetime:
        """Return when a timetable time is, also on days the clocks change."""
        noon = datetime.combine(day, time(12), self.time_zone).astimezone(UTC)
        return noon + timedelta(seconds=seconds) - timedelta(hours=12)


def read_timetable(path: Path, numbers: Collection[str]) -> Timetable:
    """Read what the file says about the stops with these numbers. Blocking."""
    with _opened(path) as archive:
        return _read(archive, numbers)


def search_stops(path: Path, query: str, home: tuple[float, float]) -> list[Stop]:
    """Return the stops that fit a street or place, the best first. Blocking.

    Without a query, they're the ones near home. Stops that can't be boarded
    are left out.
    """
    with _opened(path) as archive:
        numbers = _find_numbers(archive, query, home)[:MAX_CHECKED]
        if not numbers:
            return []
        stops = _read(archive, numbers).stops
    found = [stops[number] for number in numbers if stops[number].visits]
    return found[:MAX_FOUND]


@contextmanager
def _opened(path: Path) -> Iterator[zipfile.ZipFile]:
    """Open the file, and raise TimetableError for anything wrong with it."""
    try:
        with zipfile.ZipFile(path) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED_SIZE:
                raise ValueError("too big when unpacked")
            yield archive
    except (
        OSError,
        EOFError,
        NotImplementedError,
        OverflowError,
        RuntimeError,
        zlib.error,
        zipfile.BadZipFile,
        KeyError,
        IndexError,
        ValueError,
        csv.Error,
    ) as err:
        raise TimetableError(f"Can't read the timetable: {err!r}") from err


def _find_numbers(
    archive: zipfile.ZipFile, query: str, home: tuple[float, float]
) -> list[str]:
    """Return the numbers of the stops that fit a search, the best first."""
    typed = _words(query)
    common = {_COMMON_WORDS[word] for word in typed if word in _COMMON_WORDS} - {""}
    # Without any other word, as in "Bay St", the common ones have to do.
    wanted = {word for word in typed if word not in _COMMON_WORDS} or common
    if query.strip() and not wanted:
        return []
    ranked = []
    for stop_id, code, name, latitude, longitude in _stop_rows(archive):
        away = _kilometers(home, latitude, longitude)
        if not wanted:
            if away <= NEARBY_KM:
                ranked.append((0, 0, 0, away, name, code or stop_id))
            continue
        words = _words(name)
        scores = [
            max(_score(word, other) for other in words) for word in wanted if words
        ]
        hits = sum(score > 0 for score in scores)
        if hits:
            shared = len(common & {_COMMON_WORDS.get(word) for word in words})
            ranked.append((-hits, -sum(scores), -shared, away, name, code or stop_id))
    ranked.sort()
    if ranked and ranked[0][0] == -len(wanted):
        ranked = [item for item in ranked if item[0] == ranked[0][0]]
    return list(dict.fromkeys(item[-1] for item in ranked))


def _words(text: str) -> list[str]:
    """Return the words of a name, with 14 for 14th and MLK for the long name."""
    words = re.findall(r"[^\W_]+", text.casefold())
    words = [re.sub(r"^(\d+)(st|nd|rd|th)$", r"\1", word) for word in words]
    if {"martin", "luther", "king"}.issubset(words):
        words.append("mlk")
    return words


def _score(wanted: str, word: str) -> int:
    """Return how well a word fits: 3 for the same, 0 for not at all."""
    if word == wanted:
        return 3
    # One letter is the name of a bay, not a part of a word.
    if len(wanted) == 1:
        return 0
    if word.startswith(wanted):
        return 2
    return int(len(wanted) > 2 and wanted in word)


def _kilometers(home: tuple[float, float], latitude: str, longitude: str) -> float:
    if not (latitude and longitude):
        return float("inf")
    north = float(latitude) - home[0]
    east = (float(longitude) - home[1]) * cos(radians(home[0]))
    return hypot(north, east) * 111.2


def _read(archive: zipfile.ZipFile, numbers: Collection[str]) -> Timetable:
    time_zone = DEFAULT_TIME_ZONE
    for (zone,) in _rows(archive, "agency.txt", "agency_timezone"):
        time_zone = zone or time_zone
        break
    try:
        zone_info = ZoneInfo(time_zone)
    except (KeyError, ValueError):
        # Some systems lack old names such as US/Pacific.
        zone_info = ZoneInfo(DEFAULT_TIME_ZONE)

    routes = {
        route_id: short or long
        for route_id, short, long in _rows(
            archive, "routes.txt", "route_id", "route_short_name?", "route_long_name?"
        )
    }
    stops, names = _read_stops(archive, set(numbers))
    by_id = {stop_id: stop for stop in stops.values() for stop_id in stop.ids}

    # Calls at the wanted stops, and where every trip ends.
    calls: list[tuple[str, Stop, int, int, str]] = []
    ends: dict[str, tuple[int, str]] = {}
    for trip_id, stop_id, sequence, leaves, arrives, pickup, headsign in _rows(
        archive,
        "stop_times.txt",
        "trip_id",
        "stop_id",
        "stop_sequence",
        "departure_time",
        "arrival_time?",
        "pickup_type?",
        "stop_headsign?",
    ):
        number = int(sequence)
        if trip_id not in ends or number > ends[trip_id][0]:
            ends[trip_id] = (number, stop_id)
        stop = by_id.get(stop_id)
        if stop is None or pickup == "1" or not (leaves or arrives):
            continue
        calls.append((trip_id, stop, number, _seconds(leaves or arrives), headsign))

    wanted = {call[0] for call in calls}
    trips = {
        trip_id: (route_id, service_id, headsign)
        for trip_id, route_id, service_id, headsign in _rows(
            archive, "trips.txt", "trip_id", "route_id", "service_id", "trip_headsign?"
        )
        if trip_id in wanted
    }
    for trip_id, stop, number, seconds, stop_headsign in calls:
        last, last_stop = ends[trip_id]
        # Nobody can get on where a trip ends.
        if trip_id not in trips or number == last:
            continue
        route_id, service_id, headsign = trips[trip_id]
        stop.visits.append(
            Visit(
                trip_id,
                service_id,
                routes.get(route_id, route_id),
                _destination(stop_headsign or headsign or names.get(last_stop, "")),
                seconds,
                number,
            )
        )
    return Timetable(zone_info, routes, _read_services(archive), stops)


def _read_stops(
    archive: zipfile.ZipFile, numbers: set[str]
) -> tuple[dict[str, Stop], dict[str, str]]:
    names: dict[str, str] = {}
    found: dict[str, Stop] = {}
    by_code: set[str] = set()
    for stop_id, code, name, latitude, longitude in _stop_rows(archive):
        names[stop_id] = name
        place = (float(latitude), float(longitude)) if latitude and longitude else ()
        # The number on the sign is the code. Some files only have the ID.
        if code in numbers:
            by_code.add(code)
            found[code] = Stop(code, name, frozenset({stop_id, code}), *place)
        elif stop_id in numbers and stop_id not in by_code:
            found[stop_id] = Stop(stop_id, name, frozenset({stop_id}), *place)
    return found, names


def _stop_rows(
    archive: zipfile.ZipFile,
) -> Iterator[tuple[str, str, str, str, str]]:
    """Yield the ID, code, name, latitude and longitude of every stop."""
    for stop_id, code, name, latitude, longitude in _rows(
        archive,
        "stops.txt",
        "stop_id",
        "stop_code?",
        "stop_name",
        "stop_lat?",
        "stop_lon?",
    ):
        yield stop_id, code, _stop_name(name), latitude, longitude


def _read_services(archive: zipfile.ZipFile) -> dict[str, Service]:
    services: dict[str, Service] = {}
    files = set(archive.namelist())
    if "calendar.txt" in files:
        for service_id, start, end, *days in _rows(
            archive, "calendar.txt", "service_id", "start_date", "end_date", *_WEEKDAYS
        ):
            services[service_id] = Service(
                frozenset(i for i, runs in enumerate(days) if runs == "1"),
                _date(start),
                _date(end),
            )
    if "calendar_dates.txt" in files:
        for service_id, day, kind in _rows(
            archive, "calendar_dates.txt", "service_id", "date", "exception_type"
        ):
            service = services.setdefault(service_id, Service())
            (service.added if kind == "1" else service.removed).add(_date(day))
    return services


def _rows(
    archive: zipfile.ZipFile, name: str, *columns: str
) -> Iterator[tuple[str, ...]]:
    """Yield these columns of a file. One ending in "?" may be missing."""
    with archive.open(name) as raw:
        reader = csv.reader(io.TextIOWrapper(raw, "utf-8-sig", newline=""))
        header = {title.strip(): i for i, title in enumerate(next(reader, []))}
        indexes = [
            header.get(column[:-1]) if column.endswith("?") else header[column]
            for column in columns
        ]
        for row in reader:
            if row:
                yield tuple(
                    row[i].strip() if i is not None and i < len(row) else ""
                    for i in indexes
                )


def _seconds(text: str) -> int:
    hours, minutes, seconds = text.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds)


def _date(text: str) -> date:
    return datetime.strptime(text, "%Y%m%d").date()


def _stop_name(name: str) -> str:
    """Write "Main St:Oak Av" the way the signs do."""
    return " & ".join(part.strip() for part in name.split(":") if part.strip())


def _destination(name: str) -> str:
    return name[3:].strip() if name.lower().startswith("to ") else name
