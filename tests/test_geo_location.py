"""Tests for the buses on the map."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant

from custom_components.ac_transit.api import TRIP_UPDATES_PATH, VEHICLES_PATH

from .conftest import NOW, SENSOR, FakeService, go_to, setup_entry
from .feeds import at, updates, vehicles

DAY = "2026-12-30"
NORTH = (37.8150, -122.2750)


def on_map(hass: HomeAssistant) -> dict[str, dict]:
    """Return the attributes of each bus on the map."""
    return {
        state.attributes["bus"]: state.attributes
        for state in hass.states.async_all("geo_location")
    }


async def test_buses(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    service: FakeService,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Buses on the followed route appear, move, pass the stop and disappear."""
    service.answer(
        TRIP_UPDATES_PATH,
        content=updates(NOW, {"id": "W1308", "calls": [("2001", 5, at(DAY, "13:11"))]}),
    )
    service.answer(
        VEHICLES_PATH,
        content=vehicles(
            {"id": "1616", "trip": "W1308", "at": NORTH, "seen": NOW, "sequence": 2},
            {"id": "other route", "trip": "X1", "at": NORTH},
            {"id": "nowhere", "trip": "W1338", "at": (0, 0)},
            {
                "id": "old",
                "trip": "W1338",
                "at": NORTH,
                "seen": NOW - timedelta(minutes=9),
            },
        ),
    )
    await setup_entry(hass, entry)
    assert set(on_map(hass)) == {"1616"}
    state = hass.states.async_all("geo_location")[0]
    assert state.name == "12 to City College"
    assert 0.6 < float(state.state) < 0.8
    assert state.attributes["source"] == "ac_transit"
    assert state.attributes["latitude"] == NORTH[0]
    assert state.attributes["time"] == "2026-12-30T21:11:00+00:00"
    assert state.attributes["live"] is True
    assert state.attributes["passed"] is False
    assert state.attributes["entity_picture"].startswith("data:image/svg+xml,%3Csvg")

    later = at(DAY, "13:13")
    south = (37.7962, -122.2793)
    service.answer(TRIP_UPDATES_PATH, content=updates(later))
    service.answer(
        VEHICLES_PATH,
        content=vehicles({"id": "1616", "trip": "W1308", "at": south, "seen": later}),
    )
    await go_to(hass, freezer, later)
    assert on_map(hass)["1616"]["latitude"] == south[0]
    assert on_map(hass)["1616"]["passed"] is True

    service.answer(VEHICLES_PATH, content=vehicles())
    await go_to(hass, freezer, at(DAY, "13:15"))
    assert on_map(hass) == {}


async def test_passed_by_sequence(
    hass: HomeAssistant, entry: MockConfigEntry, service: FakeService
) -> None:
    """The position feed can also tell that a bus is past the stop."""
    service.answer(
        VEHICLES_PATH,
        content=vehicles({"id": "1", "trip": "W1238", "at": NORTH, "sequence": 9}),
    )
    await setup_entry(hass, entry)
    assert on_map(hass)["1"]["passed"] is True


async def test_positions_fail(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    service: FakeService,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Without positions the times still work, and old positions go away."""
    service.answer(
        VEHICLES_PATH,
        content=vehicles({"id": "1", "trip": "W1308", "at": NORTH, "seen": NOW}),
    )
    await setup_entry(hass, entry)
    service.answer(VEHICLES_PATH, status=500)
    await go_to(hass, freezer, at(DAY, "12:56"))
    assert set(on_map(hass)) == {"1"}
    await go_to(hass, freezer, at(DAY, "13:01"))
    assert on_map(hass) == {}
    assert hass.states.get(SENSOR).state != "unavailable"


async def test_quiet_at_night(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    service: FakeService,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Positions aren't read when no bus is due."""
    freezer.move_to(at(DAY, "03:00"))
    await setup_entry(hass, entry)
    assert service.count(VEHICLES_PATH) == 0


async def test_unload(
    hass: HomeAssistant, entry: MockConfigEntry, service: FakeService
) -> None:
    """The buses leave the map with the integration, and the stop is on it."""
    service.answer(
        VEHICLES_PATH, content=vehicles({"id": "1", "trip": "W1308", "at": NORTH})
    )
    await setup_entry(hass, entry)
    assert hass.states.get(SENSOR).attributes["latitude"] == 37.8089
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not hass.states.async_all("geo_location")
