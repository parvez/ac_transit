"""The next and previous buses of one stop.

Everything here is plain logic: it gets the timetable, the live feed and the
time, and never waits for anything.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from .const import LIVE_AHEAD, LIVE_BEHIND, NEXT_BUSES, PREVIOUS_BUSES
from .live import LiveCall, LiveFeed, LiveTrip
from .timetable import Stop, Timetable, Visit

# A bus that drops out of the live feed this close to its time has left.
LEAVING = timedelta(minutes=2)
# Otherwise its last live time is kept this long, then the timetable counts.
KEEP_LIVE = timedelta(minutes=5)
# How long buses are remembered.
REMEMBER = timedelta(days=2)

DAYS_BACK = 3
DAYS_AHEAD = 8

type Key = tuple[str, str, int]


@dataclass(frozen=True, slots=True)
class Departure:
    """A bus leaving the stop."""

    route: str
    destination: str
    time: datetime
    scheduled: datetime | None
    live: bool = False
    canceled: bool = False


@dataclass(slots=True)
class Memory:
    """What the live feed last said about a bus."""

    route: str
    destination: str
    scheduled: datetime | None
    expected: datetime
    seen: datetime
    live: bool = True
    left: bool = False
    canceled: bool = False

    def as_departure(self) -> Departure:
        """Return the bus as it's shown."""
        return Departure(
            self.route,
            self.destination,
            self.expected,
            self.scheduled,
            live=self.live and not self.canceled,
            canceled=self.canceled,
        )


@dataclass(frozen=True, slots=True)
class Board:
    """What's shown for a stop."""

    upcoming: tuple[Departure, ...] = ()
    previous: tuple[Departure, ...] = ()

    @property
    def next(self) -> Departure | None:
        """Return the next bus that runs."""
        return next((bus for bus in self.upcoming if not bus.canceled), None)


class StopTracker:
    """Follows the buses of a stop and remembers the ones that left."""

    def __init__(self, route: str | None = None) -> None:
        self.route = route
        self.memory: dict[Key, Memory] = {}

    def visits(self, stop: Stop) -> list[Visit]:
        """Return the calls of the chosen route, or of every route."""
        return [v for v in stop.visits if self.route in (None, v.route)]

    def _planned(
        self, timetable: Timetable, stop: Stop, days: Iterator[date]
    ) -> Iterator[tuple[Key, Visit, datetime]]:
        visits = self.visits(stop)
        for day in days:
            for visit in visits:
                if timetable.runs_on(visit.service_id, day):
                    yield (
                        (visit.trip_id, day.isoformat(), visit.sequence),
                        visit,
                        timetable.moment(day, visit.seconds),
                    )

    def wants_live(self, timetable: Timetable, stop: Stop, now: datetime) -> bool:
        """Return whether a bus is due around now."""
        today = now.astimezone(timetable.time_zone).date()
        days = (today + timedelta(days=n) for n in range(-1, 2))
        return any(
            now - LIVE_BEHIND <= planned <= now + LIVE_AHEAD
            for _, _, planned in self._planned(timetable, stop, days)
        )

    def find(
        self, timetable: Timetable, stop: Stop, trip_id: str, now: datetime
    ) -> tuple[Visit, Departure, bool] | None:
        """Return a trip's call here closest to now, and whether the bus has left."""
        today = now.astimezone(timetable.time_zone).date()
        days = (today + timedelta(days=n) for n in range(-1, 2))
        calls = [
            call
            for call in self._planned(timetable, stop, days)
            if call[1].trip_id == trip_id
        ]
        if not calls:
            return None
        key, visit, moment = min(calls, key=lambda call: abs(call[2] - now))
        if memory := self.memory.get(key):
            return visit, memory.as_departure(), memory.left
        bus = Departure(visit.route, visit.destination, moment, moment)
        # The timetable alone can't tell that a bus has been here.
        return visit, bus, False

    def update(
        self,
        timetable: Timetable,
        stop: Stop,
        now: datetime,
        feed: LiveFeed | None = None,
    ) -> Board:
        """Return the buses at this time. No feed means no live times are known."""
        today = now.astimezone(timetable.time_zone).date()
        planned = {
            key: (visit, moment)
            for key, visit, moment in self._planned(
                timetable,
                stop,
                (today + timedelta(days=n) for n in range(-DAYS_BACK, DAYS_AHEAD + 1)),
            )
        }
        seen: set[Key] = set()
        if feed is not None:
            seen = self._read_feed(timetable, stop, now, feed, planned)
        self._forget(now, feed is not None, seen, planned)

        buses = [
            Departure(visit.route, visit.destination, moment, moment)
            for key, (visit, moment) in planned.items()
            if key not in self.memory
        ]
        buses += [memory.as_departure() for memory in self.memory.values()]
        buses.sort(key=lambda bus: (bus.time, bus.route, bus.destination))

        upcoming: list[Departure] = []
        running = 0
        for bus in buses:
            if bus.time <= now:
                continue
            # A canceled bus is shown, but doesn't take the place of one that runs.
            upcoming.append(bus)
            running += not bus.canceled
            if running == NEXT_BUSES:
                break
        previous = [bus for bus in buses if bus.time <= now and not bus.canceled]
        return Board(tuple(upcoming), tuple(previous[-PREVIOUS_BUSES:]))

    def _read_feed(
        self,
        timetable: Timetable,
        stop: Stop,
        now: datetime,
        feed: LiveFeed,
        planned: dict[Key, tuple[Visit, datetime]],
    ) -> set[Key]:
        by_trip: dict[str, list[Key]] = {}
        for key in planned:
            by_trip.setdefault(key[0], []).append(key)

        seen: set[Key] = set()
        for trip in feed.trips:
            keys = by_trip.get(trip.trip_id)
            if keys is None:
                if trip.extra:
                    seen |= self._read_extra(timetable, stop, now, trip)
                continue
            if trip.day is not None:
                day = trip.day.isoformat()
            else:
                day = min(keys, key=lambda key: abs(planned[key][1] - now))[1]
            for key in keys:
                if key[1] == day and self._read_trip(
                    key, *planned[key], stop.ids, now, trip
                ):
                    seen.add(key)
        return seen

    def _read_trip(
        self,
        key: Key,
        visit: Visit,
        scheduled: datetime,
        stop_ids: Collection[str],
        now: datetime,
        trip: LiveTrip,
    ) -> bool:
        """Note what the feed says about a planned bus. Return if it says anything."""
        call = _find_call(trip, visit, scheduled, stop_ids)
        fresh = Memory(visit.route, visit.destination, scheduled, scheduled, now)
        if trip.canceled or (call is not None and call.skipped):
            fresh.canceled = True
            self.memory[key] = fresh
            return True

        expected = None
        if call is not None:
            if call.time is not None:
                expected = call.time
            elif call.delay is not None:
                expected = scheduled + call.delay
        else:
            sequences = [c.sequence for c in trip.calls if c.sequence is not None]
            if sequences and min(sequences) > visit.sequence:
                # Only later stops are left in the feed: the bus has been here.
                self._has_left(key, fresh, now)
                return True
            # A delay lasts until the feed says otherwise.
            delays = [
                c.delay
                for c in trip.calls
                if c.sequence is not None
                and c.sequence < visit.sequence
                and c.delay is not None
            ]
            delay = delays[-1] if delays else trip.delay
            if delay is not None:
                expected = scheduled + delay
        if expected is None:
            return False
        fresh.expected = expected
        self.memory[key] = fresh
        return True

    def _has_left(self, key: Key, fresh: Memory, now: datetime) -> None:
        known = self.memory.get(key)
        if known is None or known.canceled:
            # It left before we looked, so the timetable is the best guess.
            known = fresh
            known.live = False
            self.memory[key] = known
        known.expected = min(known.expected, now)
        known.seen = now
        known.left = True

    def _read_extra(
        self, timetable: Timetable, stop: Stop, now: datetime, trip: LiveTrip
    ) -> set[Key]:
        """Note a bus that isn't in the timetable."""
        route = timetable.routes.get(trip.route_id, trip.route_id)
        served = stop.directions()
        if route not in served or self.route not in (None, route):
            return set()
        seen: set[Key] = set()
        # The last call is where the trip ends.
        for number, call in enumerate(trip.calls[:-1]):
            if call.stop_id not in stop.ids or call.time is None or call.skipped:
                continue
            day = trip.day or call.time.astimezone(timetable.time_zone).date()
            sequence = call.sequence if call.sequence is not None else number
            key = (trip.trip_id, day.isoformat(), sequence)
            self.memory[key] = Memory(route, served[route][0], None, call.time, now)
            seen.add(key)
        return seen

    def _forget(
        self,
        now: datetime,
        has_feed: bool,
        seen: set[Key],
        planned: dict[Key, tuple[Visit, datetime]],
    ) -> None:
        """Decide about buses the feed no longer mentions, and drop old ones."""
        for key, memory in list(self.memory.items()):
            if memory.expected < now - REMEMBER:
                del self.memory[key]
                continue
            if key in seen or memory.left:
                continue
            expired = now - memory.seen > KEEP_LIVE
            if memory.canceled:
                # Gone from the feed well before its time: it runs after all.
                if has_feed and expired and memory.expected > now:
                    del self.memory[key]
            elif memory.expected <= now or (
                has_feed and memory.expected - now <= LEAVING
            ):
                memory.expected = min(memory.expected, now)
                memory.left = True
            elif expired:
                del self.memory[key]

    def dump(self) -> list[dict[str, Any]]:
        """Return what's remembered, to save it."""
        return [
            {
                "key": list(key),
                "route": m.route,
                "destination": m.destination,
                "scheduled": m.scheduled.isoformat() if m.scheduled else None,
                "expected": m.expected.isoformat(),
                "seen": m.seen.isoformat(),
                "live": m.live,
                "left": m.left,
                "canceled": m.canceled,
            }
            for key, m in self.memory.items()
        ]

    def load(self, saved: list[dict[str, Any]]) -> None:
        """Take back what was saved."""
        for item in saved:
            trip_id, day, sequence = item["key"]
            scheduled = item["scheduled"]
            self.memory[(trip_id, day, sequence)] = Memory(
                item["route"],
                item["destination"],
                datetime.fromisoformat(scheduled) if scheduled else None,
                datetime.fromisoformat(item["expected"]),
                datetime.fromisoformat(item["seen"]),
                item["live"],
                item["left"],
                item["canceled"],
            )


def _find_call(
    trip: LiveTrip, visit: Visit, scheduled: datetime, stop_ids: Collection[str]
) -> LiveCall | None:
    """Return the part of the feed about this call. A trip can pass a stop twice."""
    calls = [call for call in trip.calls if call.stop_id in stop_ids]
    if not calls:
        # The feed may name stops by their place in the trip only.
        calls = [call for call in trip.calls if not call.stop_id]
        return next((c for c in calls if c.sequence == visit.sequence), None)
    exact = [call for call in calls if call.sequence == visit.sequence]
    if exact:
        return exact[0]
    if len(calls) > 1:
        timed = [call for call in calls if call.time is not None]
        if timed:
            return min(timed, key=lambda call: abs(call.time - scheduled))
    return calls[0]
