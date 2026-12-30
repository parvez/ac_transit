"""The buses on the map. Each one is there only while it's on its trip."""

from __future__ import annotations

from html import escape
from typing import Any
from urllib.parse import quote

from homeassistant.components.geo_location import GeolocationEvent
from homeassistant.const import UnitOfLength
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import ACTransitConfigEntry, ACTransitCoordinator, Bus

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ACTransitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Put buses on the map as they appear."""
    coordinator = entry.runtime_data
    shown: dict[str, BusLocation] = {}

    @callback
    def update() -> None:
        for vehicle_id in set(shown) - set(coordinator.buses):
            entity = shown.pop(vehicle_id)
            hass.async_create_task(entity.async_remove(force_remove=True))
        fresh = [
            BusLocation(coordinator, bus)
            for vehicle_id, bus in coordinator.buses.items()
            if vehicle_id not in shown
        ]
        shown.update({entity.vehicle_id: entity for entity in fresh})
        async_add_entities(fresh)

    entry.async_on_unload(coordinator.async_add_listener(update))
    update()


class BusLocation(CoordinatorEntity[ACTransitCoordinator], GeolocationEvent):
    """A bus. Its state is the distance to the stop."""

    _attr_source = DOMAIN
    _attr_icon = "mdi:bus"
    _attr_unit_of_measurement = UnitOfLength.KILOMETERS
    _attr_attribution = "Data provided by AC Transit"
    _attr_should_poll = False
    _unrecorded_attributes = frozenset({"entity_picture"})

    def __init__(self, coordinator: ACTransitCoordinator, bus: Bus) -> None:
        super().__init__(coordinator)
        self.vehicle_id = bus.vehicle.vehicle_id
        self._show(bus)

    @callback
    def _handle_coordinator_update(self) -> None:
        # A bus that's gone is about to be removed.
        if bus := self.coordinator.buses.get(self.vehicle_id):
            self._show(bus)
            self.async_write_ha_state()

    def _show(self, bus: Bus) -> None:
        departure = bus.departure
        self._attr_name = " to ".join(
            filter(None, (departure.route, departure.destination))
        )
        self._attr_latitude = bus.vehicle.latitude
        self._attr_longitude = bus.vehicle.longitude
        self._attr_distance = bus.distance
        self._attr_entity_picture = _marker(
            departure.route, bus.vehicle.bearing, bus.passed
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return which bus it is, and when it's at the stop."""
        bus = self.coordinator.buses.get(self.vehicle_id)
        if bus is None:
            return {}
        return {
            "route": bus.departure.route,
            "destination": bus.departure.destination,
            "bus": self.vehicle_id,
            "stop": bus.stop.number,
            "stop_name": bus.stop.name,
            "time": bus.departure.time.isoformat(timespec="seconds"),
            "live": bus.departure.live,
            "passed": bus.passed,
            "seen": bus.vehicle.seen.isoformat() if bus.vehicle.seen else None,
        }


def _marker(route: str, bearing: float | None, passed: bool) -> str:
    """Draw the marker: the route's number, and an arrow the way the bus goes."""
    color = "#757575" if passed else "#0277bd"
    size = {1: 46, 2: 44, 3: 38}.get(len(route), 28)
    arrow = (
        ""
        if bearing is None
        else f'<path d="M50 0 61 15 39 15Z" fill="#ffb300" transform="rotate({bearing:.0f} 50 50)"/>'
    )
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        f'<circle cx="50" cy="50" r="50" fill="{color}"/>{arrow}'
        f'<text x="50" y="51" dy=".35em" text-anchor="middle" fill="#fff" '
        f'font-family="Roboto,Arial,sans-serif" font-weight="700" font-size="{size}">'
        f"{escape(route)}</text></svg>"
    )
    return f"data:image/svg+xml,{quote(svg, safe='')}"
