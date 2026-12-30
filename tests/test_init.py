"""Tests for following a stop in Home Assistant."""

from __future__ import annotations

from datetime import datetime, timedelta
import json
from pathlib import Path

from aiohttp import ClientConnectionError
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from custom_components.ac_transit.api import (
    ALERTS_PATH,
    TIMETABLE_PATH,
    TRIP_UPDATES_PATH,
)
from custom_components.ac_transit.diagnostics import async_get_config_entry_diagnostics

from .conftest import NOW, SENSOR, TOKEN, FakeService, go_to, setup_entry
from .feeds import alerts, at, files, updates, zipped

DAY = "2026-12-30"


def live(created: datetime, trip: str, when: datetime) -> bytes:
    """Return a feed with one bus."""
    return updates(created, {"id": trip, "calls": [("2001", 5, when)]})


async def test_sensor(
    hass: HomeAssistant, entry: MockConfigEntry, service: FakeService
) -> None:
    """The sensor has the next bus, and the others as attributes."""
    service.answer(TRIP_UPDATES_PATH, content=live(NOW, "W1308", at(DAY, "13:11")))
    assert await setup_entry(hass, entry)
    state = hass.states.get(SENSOR)
    assert datetime.fromisoformat(state.state) == at(DAY, "13:11")
    assert state.attributes["stop_name"] == "Main St & Oak Av"
    assert state.attributes["live_times"] == "on"
    assert state.attributes["upcoming"][0] == {
        "route": "12",
        "destination": "City College",
        "time": "2026-12-30T21:11:00+00:00",
        "scheduled": "2026-12-30T21:08:00+00:00",
        "status": "live",
    }
    assert len(state.attributes["upcoming"]) == 5
    assert [bus["status"] for bus in state.attributes["previous"]] == ["scheduled"] * 2


async def test_previous_bus_survives_a_restart(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    service: FakeService,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A bus that left is remembered with its real time, also after a restart."""
    service.answer(TRIP_UPDATES_PATH, content=live(NOW, "W1238", at(DAY, "12:55")))
    await setup_entry(hass, entry)
    service.answer(TRIP_UPDATES_PATH, content=updates(at(DAY, "12:56")))
    await go_to(hass, freezer, at(DAY, "12:56"))
    left = hass.states.get(SENSOR).attributes["previous"][-1]
    assert (left["time"], left["status"]) == ("2026-12-30T20:55:00+00:00", "live")

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SENSOR).attributes["previous"][-1] == left


@pytest.mark.parametrize(
    "answer",
    [
        {"status": 500},
        {"exc": TimeoutError()},
        {"exc": ClientConnectionError(f"https://x/?token={TOKEN}")},
        {"content": b"<html>"},
        {"content": live(NOW - timedelta(minutes=20), "W1308", at(DAY, "13:20"))},
    ],
    ids=["error", "timeout", "no connection", "not a feed", "old feed"],
)
async def test_live_times_unavailable(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    service: FakeService,
    caplog: pytest.LogCaptureFixture,
    answer: dict,
) -> None:
    """Without live times the timetable is shown, and the token isn't logged."""
    service.answer(TRIP_UPDATES_PATH, **answer)
    await setup_entry(hass, entry)
    state = hass.states.get(SENSOR)
    assert datetime.fromisoformat(state.state) == at(DAY, "13:08")
    assert state.attributes["live_times"] == "unavailable"
    messages = [r.getMessage() for r in caplog.records if "ac_transit" in r.name]
    assert any("No live times" in message for message in messages)
    assert not any(TOKEN in message for message in messages)


async def test_quiet_at_night(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    service: FakeService,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The live feed isn't read when no bus is due."""
    freezer.move_to(at(DAY, "03:00"))
    await setup_entry(hass, entry)
    assert service.count(TRIP_UPDATES_PATH) == 0
    assert hass.states.get(SENSOR).attributes["live_times"] == "idle"


async def test_timetable_is_renewed(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    service: FakeService,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A new timetable is used, and a failed download keeps the old one."""
    await setup_entry(hass, entry)
    assert service.count(TIMETABLE_PATH) == 1

    service.answer(TIMETABLE_PATH, text="<html>Down</html>")
    await go_to(hass, freezer, at("2027-01-04", "12:54"))
    assert service.count(TIMETABLE_PATH) == 2
    state = hass.states.get(SENSOR)
    assert datetime.fromisoformat(state.state) == at("2027-01-04", "13:08")

    content = files()
    content["stop_times.txt"] = content["stop_times.txt"].replace(
        "13:08:00", "13:05:00"
    )
    service.answer(TIMETABLE_PATH, content=zipped(content))
    await go_to(hass, freezer, at("2027-01-05", "12:54"))
    state = hass.states.get(SENSOR)
    assert datetime.fromisoformat(state.state) == at("2027-01-05", "13:05")


async def test_stop_disappears(
    hass: HomeAssistant, entry: MockConfigEntry, service: FakeService
) -> None:
    """A stop that's no longer in the timetable is unavailable."""
    content = files()
    content["stops.txt"] = content["stops.txt"].replace("50001", "50002")
    service.answer(TIMETABLE_PATH, content=zipped(content))
    await setup_entry(hass, entry)
    assert hass.states.get(SENSOR).state == "unavailable"


async def test_alerts(
    hass: HomeAssistant, entry: MockConfigEntry, service: FakeService
) -> None:
    """Only current alerts about this route, this stop or everything are shown."""
    hour = timedelta(hours=1)
    service.answer(
        ALERTS_PATH,
        content=alerts(
            {"title": "Sunday Schedules"},
            {"title": "Detour", "route": "12"},
            {"title": "Stop moved", "stop": "2001"},
            {"title": "Other route", "route": "99R"},
            {"title": "Other stop", "stop": "1000"},
            {"title": "Now", "start": NOW - hour, "end": NOW + hour},
            {"title": "Later", "start": NOW + hour, "end": NOW + 2 * hour},
        ),
    )
    await setup_entry(hass, entry)
    shown = hass.states.get(SENSOR).attributes["alerts"]
    assert [a["title"] for a in shown] == [
        "Sunday Schedules",
        "Detour",
        "Stop moved",
        "Now",
    ]


async def test_alerts_fail(
    hass: HomeAssistant, entry: MockConfigEntry, service: FakeService
) -> None:
    """The buses don't depend on the alerts."""
    service.answer(ALERTS_PATH, status=500)
    await setup_entry(hass, entry)
    assert hass.states.get(SENSOR).attributes["alerts"] == []


async def test_no_timetable(
    hass: HomeAssistant, entry: MockConfigEntry, service: FakeService
) -> None:
    """Home Assistant tries again later when there's no timetable at all."""
    service.answer(TIMETABLE_PATH, status=503)
    assert not await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert TOKEN not in (entry.reason or "")


async def test_token_refused(
    hass: HomeAssistant, entry: MockConfigEntry, service: FakeService
) -> None:
    """A refused token asks for a new one."""
    service.answer(TIMETABLE_PATH, status=401)
    assert not await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert next(entry.async_get_active_flows(hass, {"reauth"}))


async def test_remove(
    hass: HomeAssistant, entry: MockConfigEntry, service: FakeService, storage: Path
) -> None:
    """Removing the integration deletes its files."""
    await setup_entry(hass, entry)
    folder = storage / "ac_transit" / entry.entry_id
    assert (folder / "timetable.zip").exists()
    await hass.config_entries.async_remove(entry.entry_id)
    assert not folder.exists()


async def test_diagnostics(
    hass: HomeAssistant, entry: MockConfigEntry, service: FakeService
) -> None:
    """The diagnostics show whether the feeds match, without the token."""
    service.answer(
        TRIP_UPDATES_PATH,
        content=updates(
            NOW,
            {"id": "W1308", "calls": [("2001", 5, at(DAY, "13:11"))]},
            {"id": "OTHER", "calls": [("2001", 5, at(DAY, "13:11"))]},
        ),
    )
    await setup_entry(hass, entry)
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["stops"][0]["trips_in_live_feed"] == 1
    assert result["unknown_trip_ids"] == ["OTHER"]
    assert TOKEN not in json.dumps(result)
