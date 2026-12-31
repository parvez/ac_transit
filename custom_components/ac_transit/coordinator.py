"""Keeping the timetable and the live times up to date."""

from __future__ import annotations

import asyncio
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime
import logging
from pathlib import Path
import shutil
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import STORAGE_DIR, Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.location import distance

from .api import ACTransitClient, ApiAuthError, ApiError
from .board import Board, Departure, StopTracker
from .const import (
    ALERTS_INTERVAL,
    CONF_ROUTE,
    CONF_STOP,
    DOMAIN,
    FEED_MAX_AGE,
    TIMETABLE_CHECK,
    TIMETABLE_MAX_AGE,
    UPDATE_INTERVAL,
)
from .live import (
    Alert,
    FeedError,
    LiveFeed,
    Vehicle,
    read_alerts,
    read_trip_updates,
    read_vehicles,
)
from .timetable import Stop, Timetable, TimetableError, read_timetable, search_stops

_LOGGER = logging.getLogger(__name__)

# Whether live times are being read: yes, not needed now, or not working.
LIVE_ON = "on"
LIVE_IDLE = "idle"
LIVE_UNAVAILABLE = "unavailable"

SAVE_DELAY = 300
STORAGE_VERSION = 1

type ACTransitConfigEntry = ConfigEntry[ACTransitCoordinator]


@dataclass(frozen=True, slots=True)
class StopData:
    """What's known about one stop."""

    stop: Stop | None
    board: Board = field(default_factory=Board)
    alerts: tuple[Alert, ...] = ()


@dataclass(frozen=True, slots=True)
class Bus:
    """A bus on its way to one of the stops, or past it."""

    vehicle: Vehicle
    stop: Stop
    departure: Departure
    passed: bool
    # Kilometers from the stop, in a straight line.
    distance: float | None


def _folder(hass: HomeAssistant, entry_id: str) -> Path:
    return Path(hass.config.path(STORAGE_DIR, DOMAIN, entry_id))


def _store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")


async def async_remove_files(hass: HomeAssistant, entry_id: str) -> None:
    """Delete what an entry saved."""
    await _store(hass, entry_id).async_remove()
    folder = _folder(hass, entry_id)
    await hass.async_add_executor_job(shutil.rmtree, folder, True)


class ACTransitCoordinator(DataUpdateCoordinator[dict[str, StopData]]):
    """Reads AC Transit once for all stops."""

    config_entry: ACTransitConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ACTransitConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = ACTransitClient(
            async_get_clientsession(hass), entry.data[CONF_TOKEN]
        )
        self.trackers = {
            subentry_id: StopTracker(subentry.data.get(CONF_ROUTE))
            for subentry_id, subentry in entry.subentries.items()
        }
        self.numbers = {
            subentry_id: subentry.data[CONF_STOP]
            for subentry_id, subentry in entry.subentries.items()
        }
        self.timetable: Timetable | None = None
        self.live_status = LIVE_IDLE
        self.feed: LiveFeed | None = None
        self.buses: dict[str, Bus] = {}
        self._vehicles: list[Vehicle] = []
        self._path = _folder(hass, entry.entry_id) / "timetable.zip"
        self._file_lock = asyncio.Lock()
        self._check_timetable: datetime | None = None
        self._alerts: list[Alert] = []
        self._alerts_read: datetime | None = None
        self._store = _store(hass, entry.entry_id)

    async def async_load(self) -> None:
        """Take back the buses remembered before a restart."""
        saved = await self._store.async_load() or {}
        for subentry_id, tracker in self.trackers.items():
            try:
                tracker.load(saved.get(subentry_id, []))
            except (KeyError, TypeError, ValueError):
                _LOGGER.warning("Couldn't read the saved buses; starting fresh")
                tracker.memory.clear()

    async def async_save(self) -> None:
        """Save the remembered buses now."""
        await self._store.async_save(self._to_save())

    def _to_save(self) -> dict[str, Any]:
        return {key: tracker.dump() for key, tracker in self.trackers.items()}

    async def async_find_stop(self, number: str) -> Stop | None:
        """Return a stop that isn't followed yet, from the timetable."""
        async with self._file_lock:
            await self._async_refresh_file()
            timetable = await self._async_read_file([number])
        return timetable.stops.get(number)

    async def async_search_stops(self, query: str) -> list[Stop]:
        """Return the stops for a street or place, or the ones near home."""
        config = self.hass.config
        async with self._file_lock:
            await self._async_refresh_file()
            return await self.hass.async_add_executor_job(
                search_stops, self._path, query, (config.latitude, config.longitude)
            )

    async def _async_update_data(self) -> dict[str, StopData]:
        if not self.trackers:
            return {}
        now = dt_util.utcnow()
        timetable = await self._async_timetable(now)
        feed = await self._async_feed(timetable, now)
        await self._async_read_vehicles(timetable)
        await self._async_read_alerts(now)
        data = {}
        for subentry_id, tracker in self.trackers.items():
            stop = timetable.stops.get(self.numbers[subentry_id])
            if stop is None:
                data[subentry_id] = StopData(None)
                continue
            data[subentry_id] = StopData(
                stop,
                tracker.update(timetable, stop, now, feed),
                self._alerts_for(timetable, stop, tracker, now),
            )
        self.buses = self._find_buses(timetable, now)
        self._store.async_delay_save(self._to_save, SAVE_DELAY)
        return data

    # ---------- Timetable ----------

    async def _async_timetable(self, now: datetime) -> Timetable:
        """Return the timetable, with a new one twice a day."""
        if self.timetable is not None and (
            self._check_timetable is not None and now < self._check_timetable
        ):
            return self.timetable
        async with self._file_lock:
            try:
                fresh = await self._async_refresh_file()
                if fresh or self.timetable is None:
                    self.timetable = await self._async_read_file(self.numbers.values())
            except ApiAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except (ApiError, TimetableError) as err:
                if self.timetable is None:
                    raise UpdateFailed(str(err)) from err
                _LOGGER.warning("Keeping the timetable from before: %s", err)
        self._check_timetable = now + TIMETABLE_CHECK
        return self.timetable

    async def _async_refresh_file(self) -> bool:
        """Download the timetable if the file is old. Return if it's a new one.

        A failed download leaves the old file in place, and it's used if there is one.
        """
        run = self.hass.async_add_executor_job
        age = await run(_file_age, self._path)
        if age is not None and 0 <= age < TIMETABLE_MAX_AGE.total_seconds():
            return False
        part = self._path.with_suffix(".part")
        await run(_make_folder, self._path.parent)
        try:
            await self.client.async_download_timetable(part, run)
            # Reading it for no stop at all shows whether the file is complete.
            await run(read_timetable, part, ())
        except ApiAuthError:
            raise
        except (ApiError, TimetableError) as err:
            if age is None:
                raise
            _LOGGER.warning("Using the timetable from before: %s", err)
            return False
        await run(part.replace, self._path)
        return True

    async def _async_read_file(self, numbers: Collection[str]) -> Timetable:
        return await self.hass.async_add_executor_job(
            read_timetable, self._path, list(numbers)
        )

    # ---------- Live times and alerts ----------

    async def _async_feed(self, timetable: Timetable, now: datetime) -> LiveFeed | None:
        """Return the live times, or nothing when there's no bus to look for."""
        trip_ids: set[str] = set()
        stop_ids: set[str] = set()
        wanted = False
        for subentry_id, tracker in self.trackers.items():
            if stop := timetable.stops.get(self.numbers[subentry_id]):
                trip_ids.update(visit.trip_id for visit in tracker.visits(stop))
                stop_ids |= stop.ids
                wanted = wanted or tracker.wants_live(timetable, stop, now)
        if not wanted:
            self.live_status = LIVE_IDLE
            return None
        try:
            content = await self.client.async_trip_updates()
            feed = await self.hass.async_add_executor_job(
                read_trip_updates, content, trip_ids, stop_ids
            )
            if feed.created is not None and now - feed.created > FEED_MAX_AGE:
                raise FeedError("AC Transit's live times are out of date")
        except ApiAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (ApiError, FeedError) as err:
            if self.live_status != LIVE_UNAVAILABLE:
                _LOGGER.warning("No live times, showing the timetable: %s", err)
            self.live_status = LIVE_UNAVAILABLE
            return None
        if self.live_status == LIVE_UNAVAILABLE:
            _LOGGER.info("Live times are back")
        self.live_status = LIVE_ON
        self.feed = feed
        return feed

    async def _async_read_vehicles(self, timetable: Timetable) -> None:
        """Read where the buses are, unless there's no bus to look for."""
        if self.live_status == LIVE_IDLE:
            self._vehicles = []
            return
        trip_ids = {
            visit.trip_id
            for subentry_id, tracker in self.trackers.items()
            if (stop := timetable.stops.get(self.numbers[subentry_id]))
            for visit in tracker.visits(stop)
        }
        try:
            content = await self.client.async_vehicles()
            self._vehicles = await self.hass.async_add_executor_job(
                read_vehicles, content, trip_ids
            )
        except ApiAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (ApiError, FeedError) as err:
            # The last positions are dropped once they're too old.
            _LOGGER.debug("No bus positions: %s", err)

    def _find_buses(self, timetable: Timetable, now: datetime) -> dict[str, Bus]:
        """Return each bus with the stop it reaches first."""
        buses: dict[str, Bus] = {}
        for vehicle in self._vehicles:
            if vehicle.seen is not None and now - vehicle.seen > FEED_MAX_AGE:
                continue
            for subentry_id, tracker in self.trackers.items():
                stop = timetable.stops.get(self.numbers[subentry_id])
                found = stop and tracker.find(timetable, stop, vehicle.trip_id, now)
                if not stop or not found:
                    continue
                visit, departure, left = found
                meters = None
                if stop.latitude is not None and stop.longitude is not None:
                    meters = distance(
                        vehicle.latitude,
                        vehicle.longitude,
                        stop.latitude,
                        stop.longitude,
                    )
                bus = Bus(
                    vehicle,
                    stop,
                    departure,
                    left
                    or (
                        vehicle.sequence is not None
                        and vehicle.sequence > visit.sequence
                    ),
                    None if meters is None else round(meters / 1000, 2),
                )
                known = buses.get(vehicle.vehicle_id)
                if known is None or (bus.passed, departure.time) < (
                    known.passed,
                    known.departure.time,
                ):
                    buses[vehicle.vehicle_id] = bus
        return buses

    async def _async_read_alerts(self, now: datetime) -> None:
        if self._alerts_read and now - self._alerts_read < ALERTS_INTERVAL:
            return
        self._alerts_read = now
        try:
            content = await self.client.async_alerts()
            self._alerts = await self.hass.async_add_executor_job(read_alerts, content)
        except ApiAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (ApiError, FeedError) as err:
            # The old ones still end on their own.
            _LOGGER.debug("No service alerts: %s", err)

    def _alerts_for(
        self, timetable: Timetable, stop: Stop, tracker: StopTracker, now: datetime
    ) -> tuple[Alert, ...]:
        served = {visit.route for visit in tracker.visits(stop)}
        route_ids = {key for key, name in timetable.routes.items() if name in served}
        return tuple(
            alert
            for alert in self._alerts
            if alert.active(now) and alert.concerns(route_ids, stop.ids)
        )


def _file_age(path: Path) -> float | None:
    """Return how many seconds ago a file was written, or None without one."""
    try:
        return dt_util.utcnow().timestamp() - path.stat().st_mtime
    except OSError:
        return None


def _make_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
