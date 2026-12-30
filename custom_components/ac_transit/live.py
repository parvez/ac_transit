"""Reading the live feeds (GTFS-Realtime)."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import wraps

from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2 as gtfs

_TRIP = gtfs.TripDescriptor
_STOP = gtfs.TripUpdate.StopTimeUpdate
_CANCELED = {_TRIP.CANCELED}
_EXTRA = {_TRIP.ADDED, _TRIP.UNSCHEDULED, _TRIP.DUPLICATED}


# A feed with more than this isn't normal. The dashboard gets all of it.
MAX_ALERTS = 50
MAX_TEXT = 4000


class FeedError(Exception):
    """A live feed can't be used."""


def _checked[**P, R](read: Callable[P, R]) -> Callable[P, R]:
    """Turn impossible values in a feed, such as a time in year 9999999, into FeedError."""

    @wraps(read)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return read(*args, **kwargs)
        except (ValueError, OverflowError, OSError) as err:
            raise FeedError("AC Transit's live feed has impossible values") from err

    return wrapper


@dataclass(frozen=True, slots=True)
class LiveCall:
    """What the feed says about one trip at one stop."""

    stop_id: str
    sequence: int | None
    time: datetime | None
    delay: timedelta | None
    skipped: bool = False


@dataclass(frozen=True, slots=True)
class LiveTrip:
    """What the feed says about one trip."""

    trip_id: str
    route_id: str
    day: date | None
    canceled: bool
    extra: bool
    delay: timedelta | None
    calls: tuple[LiveCall, ...]


@dataclass(frozen=True, slots=True)
class LiveFeed:
    """The live times that matter for some stops."""

    created: datetime | None
    trips: tuple[LiveTrip, ...]
    # Every trip in the feed, wanted or not.
    total: int


@dataclass(frozen=True, slots=True)
class Vehicle:
    """Where a bus is."""

    vehicle_id: str
    trip_id: str
    latitude: float
    longitude: float
    # Degrees clockwise from north, when known.
    bearing: float | None
    sequence: int | None
    seen: datetime | None


@dataclass(frozen=True, slots=True)
class Alert:
    """A service alert."""

    title: str
    description: str
    url: str
    periods: tuple[tuple[int, int], ...]
    # (route ID, stop ID, trip ID); empty strings match everything.
    targets: tuple[tuple[str, str, str], ...]

    def active(self, now: datetime) -> bool:
        """Return whether it applies now."""
        moment = now.timestamp()
        return not self.periods or any(
            start <= moment and (not end or moment < end) for start, end in self.periods
        )

    def concerns(self, route_ids: Collection[str], stop_ids: Collection[str]) -> bool:
        """Return whether it's about these routes at this stop."""
        return any(
            not trip
            and (not route or route in route_ids)
            and (not stop or stop in stop_ids)
            for route, stop, trip in self.targets
        )


@_checked
def read_trip_updates(
    content: bytes, trip_ids: Collection[str], stop_ids: Collection[str]
) -> LiveFeed:
    """Read the live times of these trips, and of extra buses at these stops."""
    feed = _parse(content)
    trips = []
    total = 0
    for entity in feed.entity:
        if entity.is_deleted or not entity.HasField("trip_update"):
            continue
        total += 1
        update = entity.trip_update
        if update.trip.trip_id in trip_ids or any(
            call.stop_id in stop_ids for call in update.stop_time_update
        ):
            trips.append(_trip(update))
    stamp = feed.header.timestamp
    created = datetime.fromtimestamp(stamp, UTC) if stamp else None
    return LiveFeed(created, tuple(trips), total)


def _trip(update: gtfs.TripUpdate) -> LiveTrip:
    trip = update.trip
    try:
        day = datetime.strptime(trip.start_date, "%Y%m%d").date()
    except ValueError:
        day = None
    return LiveTrip(
        trip.trip_id,
        trip.route_id,
        day,
        trip.schedule_relationship in _CANCELED,
        trip.schedule_relationship in _EXTRA,
        timedelta(seconds=update.delay) if update.HasField("delay") else None,
        tuple(_call(call) for call in update.stop_time_update),
    )


def _call(call: gtfs.TripUpdate.StopTimeUpdate) -> LiveCall:
    moment = delay = None
    if call.schedule_relationship != _STOP.NO_DATA:
        # When it leaves, or when it arrives if that's all there is.
        for name in ("departure", "arrival"):
            if not call.HasField(name):
                continue
            event = getattr(call, name)
            if event.time:
                moment = datetime.fromtimestamp(event.time, UTC)
            elif event.HasField("delay"):
                delay = timedelta(seconds=event.delay)
            if moment is not None or delay is not None:
                break
    return LiveCall(
        call.stop_id,
        call.stop_sequence if call.HasField("stop_sequence") else None,
        moment,
        delay,
        call.schedule_relationship == _STOP.SKIPPED,
    )


@_checked
def read_vehicles(content: bytes, trip_ids: Collection[str]) -> list[Vehicle]:
    """Read where the buses on these trips are."""
    vehicles = []
    for entity in _parse(content).entity:
        if entity.is_deleted or not entity.HasField("vehicle"):
            continue
        item = entity.vehicle
        place = item.position
        # A bus without a position is sometimes reported at 0, 0.
        if (
            item.trip.trip_id not in trip_ids
            or not (place.latitude or place.longitude)
            or not (abs(place.latitude) <= 90 and abs(place.longitude) <= 180)
        ):
            continue
        vehicles.append(
            Vehicle(
                item.vehicle.id or item.vehicle.label or entity.id,
                item.trip.trip_id,
                round(place.latitude, 6),
                round(place.longitude, 6),
                place.bearing if place.HasField("bearing") else None,
                item.current_stop_sequence
                if item.HasField("current_stop_sequence")
                else None,
                datetime.fromtimestamp(item.timestamp, UTC) if item.timestamp else None,
            )
        )
    return vehicles


@_checked
def read_alerts(content: bytes) -> list[Alert]:
    """Read the service alerts."""
    alerts = []
    for entity in _parse(content).entity:
        if entity.is_deleted or not entity.HasField("alert"):
            continue
        alert = entity.alert
        title = _text(alert.header_text)
        if not title:
            continue
        alerts.append(
            Alert(
                title,
                _text(alert.description_text),
                _text(alert.url),
                tuple((period.start, period.end) for period in alert.active_period),
                tuple(
                    (
                        target.route_id or target.trip.route_id,
                        target.stop_id,
                        target.trip.trip_id,
                    )
                    for target in alert.informed_entity
                ),
            )
        )
    return alerts[:MAX_ALERTS]


def _parse(content: bytes) -> gtfs.FeedMessage:
    feed = gtfs.FeedMessage()
    try:
        feed.ParseFromString(content)
    except DecodeError as err:
        raise FeedError("AC Transit's live feed can't be read") from err
    return feed


def _text(text: gtfs.TranslatedString) -> str:
    """Return the English text, or the first one."""
    texts = {t.language.lower()[:2]: t.text.strip() for t in reversed(text.translation)}
    found = texts.get("en") or texts.get("") or next(iter(texts.values()), "")
    return found[:MAX_TEXT]
