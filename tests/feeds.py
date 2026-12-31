"""A small made-up timetable and live feed."""

from __future__ import annotations

from datetime import datetime
import io
from typing import Any
import zipfile
from zoneinfo import ZoneInfo

from google.transit import gtfs_realtime_pb2 as gtfs

PACIFIC = ZoneInfo("America/Los_Angeles")
STOP = "50001"

# Weekday trips leave stop 50001 every 30 minutes; Sunday trips every hour.
WEEKDAY = [f"{h:02}:{m:02}" for h in range(6, 24) for m in (8, 38)] + ["24:15"]
SUNDAY = [f"{h:02}:20" for h in range(8, 20)]


def at(day: str, clock: str) -> datetime:
    """Return a Pacific time."""
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=PACIFIC)


def _shift(clock: str, minutes: int) -> str:
    hours, mins = clock.split(":")
    total = int(hours) * 60 + int(mins) + minutes
    return f"{total // 60:02}:{total % 60:02}:00"


def files() -> dict[str, str]:
    """Return the files of the timetable."""
    trips = [(f"W{c.replace(':', '')}", "WK", c) for c in WEEKDAY]
    trips += [(f"S{c.replace(':', '')}", "SU", c) for c in SUNDAY]
    trip_rows = [f"12,{service},{trip},City College" for trip, service, _ in trips]
    trip_rows += ["99R,WK,X1,Airport"]
    times = []
    for trip, _, clock in trips:
        times += [
            f"{trip},{_shift(clock, -10)},{_shift(clock, -10)},1000,1,0",
            f"{trip},{_shift(clock, 0)},{_shift(clock, 0)},2001,5,0",
            f"{trip},{_shift(clock, 30)},{_shift(clock, 30)},2005,20,1",
        ]
    times += ["X1,12:00:00,12:00:00,2001,1,0", "X1,12:30:00,12:30:00,1000,9,0"]
    return {
        "agency.txt": "agency_id,agency_name,agency_timezone\n1,AC,US/Pacific\n",
        "routes.txt": "route_id,route_short_name\n12,12\n99R,99\n",
        "stops.txt": "stop_id,stop_code,stop_name,stop_lat,stop_lon\n"
        "1000,51000,Harbor Terminal,37.8150,-122.2750\n"
        "2001,50001,Main St:Oak Av,37.8089,-122.2782\n"
        '2005,50005,"City College, Bay C",37.7463,-122.1223\n'
        "7000,57000,Unused,,\n",
        "trips.txt": "\ufeffroute_id,service_id,trip_id,trip_headsign\n"
        + "\n".join(trip_rows)
        + "\n",
        "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence,"
        "pickup_type\n" + "\n".join(times) + "\n",
        "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,saturday,"
        "sunday,start_date,end_date\n"
        "WK,1,1,1,1,1,0,0,20260801,20270403\n"
        "SU,0,0,0,0,0,1,1,20260801,20270403\n",
        # New Year's Day runs like a Sunday.
        "calendar_dates.txt": "service_id,date,exception_type\n"
        "WK,20270101,2\nSU,20270101,1\n",
    }


def more_stops() -> dict[str, str]:
    """Return the timetable with stops that are easy to mix up."""
    content = files()
    content["stops.txt"] += (
        "2002,50002,Main St:Oak Way,37.8090,-122.2780\n"
        "2003,50003,City College-Key C,37.7465,-122.1225\n"
        "2004,50004,City College-Key D,37.7466,-122.1226\n"
        "2006,50006,San Oakes Av:14th St,37.7000,-122.1000\n"
        "2007,50007,6th St:Martin Luther King Jr Way,37.7100,-122.1100\n"
    )
    content["trips.txt"] += "99R,WK,R1,Airport\n"
    content["stop_times.txt"] += "".join(
        f"R1,13:{number}0:00,13:{number}0:00,{stop},{number},0\n"
        for number, stop in enumerate((2002, 2003, 2004, 2006, 2007, 1000), 1)
    )
    return content


def zipped(content: dict[str, str] | None = None) -> bytes:
    """Return the timetable as a zip file."""
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w") as archive:
        for name, text in (content or files()).items():
            archive.writestr(name, text)
    return target.getvalue()


def updates(created: datetime, *trips: dict[str, Any]) -> bytes:
    """Return a feed of live times.

    A trip has an id, and optionally: day, canceled, extra, delay, route, and
    calls as (stop ID, sequence, time or delay in seconds or "skipped").
    """
    feed = gtfs.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = int(created.timestamp())
    for trip in trips:
        entity = feed.entity.add(id=trip["id"])
        update = entity.trip_update
        update.trip.trip_id = trip["id"]
        update.trip.route_id = trip.get("route", "12")
        if "day" in trip:
            update.trip.start_date = trip["day"]
        if trip.get("canceled"):
            update.trip.schedule_relationship = gtfs.TripDescriptor.CANCELED
        if trip.get("extra"):
            update.trip.schedule_relationship = gtfs.TripDescriptor.ADDED
        if "delay" in trip:
            update.delay = trip["delay"]
        for stop_id, sequence, when in trip.get("calls", ()):
            call = update.stop_time_update.add()
            if stop_id:
                call.stop_id = stop_id
            if sequence is not None:
                call.stop_sequence = sequence
            if when == "skipped":
                call.schedule_relationship = gtfs.TripUpdate.StopTimeUpdate.SKIPPED
            elif isinstance(when, datetime):
                call.departure.time = int(when.timestamp())
            else:
                call.departure.delay = when
    return feed.SerializeToString()


def vehicles(*buses: dict[str, Any]) -> bytes:
    """Return a feed of positions: id, trip, at, and optionally seen and sequence."""
    feed = gtfs.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    for bus in buses:
        item = feed.entity.add(id=f"e{bus['id']}").vehicle
        item.vehicle.id = bus["id"]
        item.trip.trip_id = bus["trip"]
        item.position.latitude, item.position.longitude = bus["at"]
        item.position.bearing = 180
        if "seen" in bus:
            item.timestamp = int(bus["seen"].timestamp())
        if "sequence" in bus:
            item.current_stop_sequence = bus["sequence"]
    return feed.SerializeToString()


def alerts(*items: dict[str, Any]) -> bytes:
    """Return a feed of alerts: title, and optionally route, stop, start, end."""
    feed = gtfs.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    for number, item in enumerate(items):
        alert = feed.entity.add(id=str(number)).alert
        alert.header_text.translation.add(text=item["title"], language="en")
        alert.header_text.translation.add(text="Horario", language="es")
        alert.description_text.translation.add(text="Details", language="en")
        if "start" in item:
            alert.active_period.add(
                start=int(item["start"].timestamp()), end=int(item["end"].timestamp())
            )
        target = alert.informed_entity.add()
        if "route" in item:
            target.route_id = item["route"]
        elif "stop" in item:
            target.stop_id = item["stop"]
        else:
            target.agency_id = "1"
    return feed.SerializeToString()
