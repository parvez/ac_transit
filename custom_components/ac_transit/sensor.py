"""A sensor for each stop: when the next bus leaves."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import ATTR_LATITUDE, ATTR_LONGITUDE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .board import Departure
from .const import CONF_ROUTE, CONF_STOP, DOMAIN
from .coordinator import ACTransitConfigEntry, ACTransitCoordinator, StopData

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ACTransitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a sensor for each stop."""
    for subentry in entry.subentries.values():
        async_add_entities(
            [NextBusSensor(entry.runtime_data, subentry)],
            config_subentry_id=subentry.subentry_id,
        )


class NextBusSensor(CoordinatorEntity[ACTransitCoordinator], SensorEntity):
    """When the next bus leaves, with the other buses as attributes."""

    _attr_has_entity_name = True
    _attr_translation_key = "next_bus"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_attribution = "Data provided by AC Transit"
    # These change every minute and would fill the database.
    _unrecorded_attributes = frozenset({"upcoming", "previous", "alerts"})

    def __init__(
        self, coordinator: ACTransitCoordinator, subentry: ConfigSubentry
    ) -> None:
        super().__init__(coordinator)
        self._subentry = subentry
        self._attr_unique_id = subentry.subentry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry.subentry_id)},
            name=subentry.title,
            manufacturer="AC Transit",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def _data(self) -> StopData | None:
        return self.coordinator.data.get(self._subentry.subentry_id)

    @property
    def available(self) -> bool:
        """Return False when the timetable no longer has the stop."""
        return super().available and bool(self._data and self._data.stop)

    @property
    def native_value(self) -> datetime | None:
        """Return when the next bus that runs leaves."""
        bus = self._data.board.next if self._data else None
        return bus.time if bus else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the buses around now."""
        data = self._data
        if data is None or data.stop is None:
            return {}
        place = {}
        if data.stop.latitude is not None:
            # With these, Home Assistant can put the stop on a map.
            place = {
                ATTR_LATITUDE: data.stop.latitude,
                ATTR_LONGITUDE: data.stop.longitude,
            }
        return {
            **place,
            "stop": self._subentry.data[CONF_STOP],
            "stop_name": data.stop.name,
            "route": self._subentry.data.get(CONF_ROUTE),
            "live_times": self.coordinator.live_status,
            "upcoming": [_bus(bus) for bus in data.board.upcoming],
            "previous": [_bus(bus) for bus in data.board.previous],
            "alerts": [
                {
                    "title": alert.title,
                    "description": alert.description,
                    "url": alert.url,
                }
                for alert in data.alerts
            ],
        }


def _bus(bus: Departure) -> dict[str, Any]:
    status = "canceled" if bus.canceled else "live" if bus.live else "scheduled"
    return {
        "route": bus.route,
        "destination": bus.destination,
        "time": bus.time.isoformat(timespec="seconds"),
        "scheduled": bus.scheduled.isoformat(timespec="seconds")
        if bus.scheduled
        else None,
        "status": status,
    }
