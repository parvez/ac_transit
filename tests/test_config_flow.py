"""Tests for setting up AC Transit and adding stops."""

from __future__ import annotations

from aiohttp import ClientConnectionError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.ac_transit.api import CHECK_PATH, TIMETABLE_PATH
from custom_components.ac_transit.const import CONF_ROUTE, CONF_STOP, DOMAIN

from .conftest import SENSOR, TOKEN, FakeService, setup_entry
from .feeds import more_stops, zipped


@pytest.fixture
def empty_entry() -> MockConfigEntry:
    """Return an entry without stops."""
    return MockConfigEntry(domain=DOMAIN, title="AC Transit", data={CONF_TOKEN: TOKEN})


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"status": 401}, "invalid_auth"),
        ({"status": 500}, "cannot_connect"),
        ({"exc": ClientConnectionError()}, "cannot_connect"),
    ],
)
async def test_token(
    hass: HomeAssistant, service: FakeService, answer: dict, error: str
) -> None:
    """The token is checked, and can be corrected."""
    service.answer(CHECK_PATH, **answer)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: TOKEN}
    )
    assert result["errors"] == {"base": error}
    service.answer(CHECK_PATH, text="{}")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: f" {TOKEN} "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_TOKEN: TOKEN}


async def _add(hass: HomeAssistant, entry: MockConfigEntry, stop: str):
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "stop"), context={"source": SOURCE_USER}
    )
    if result["type"] is not FlowResultType.FORM:
        return result
    return await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_STOP: stop}
    )


async def test_add_stop(
    hass: HomeAssistant, empty_entry: MockConfigEntry, service: FakeService
) -> None:
    """A stop is added with a route, and its sensor appears."""
    assert await setup_entry(hass, empty_entry)
    assert service.count(TIMETABLE_PATH) == 0

    result = await _add(hass, empty_entry, "#50001 ")
    assert result["step_id"] == "route"
    options = result["data_schema"].schema[CONF_ROUTE].config["options"]
    assert [option["label"] for option in options] == [
        "12 → City College",
        "99 → Airport",
        "All routes",
    ]
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_ROUTE: "12"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "12 · Main St & Oak Av"
    await hass.async_block_till_done()
    assert hass.states.get(SENSOR).state != "unavailable"

    result = await _add(hass, empty_entry, "50001")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_ROUTE: "12"}
    )
    assert result["reason"] == "already_configured"

    result = await _add(hass, empty_entry, "50001")
    await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_ROUTE: "all"}
    )
    await hass.async_block_till_done()
    both = hass.states.get("sensor.main_st_oak_av_next_bus")
    assert both.attributes["route"] is None


@pytest.mark.parametrize(
    ("stop", "errors"),
    [
        ("12345", {CONF_STOP: "unknown_stop"}),
        ("50005", {CONF_STOP: "no_buses"}),
        ("nowhere", {CONF_STOP: "no_match"}),
        # The test home isn't near any stop.
        (" ", {CONF_STOP: "none_nearby"}),
    ],
)
async def test_wrong_stop(
    hass: HomeAssistant,
    empty_entry: MockConfigEntry,
    service: FakeService,
    stop: str,
    errors: dict,
) -> None:
    """A stop that can't be used is explained."""
    await setup_entry(hass, empty_entry)
    assert (await _add(hass, empty_entry, stop))["errors"] == errors


async def test_find_stop(
    hass: HomeAssistant, empty_entry: MockConfigEntry, service: FakeService
) -> None:
    """A stop is found by its streets, picked from a list, and added."""
    service.answer(TIMETABLE_PATH, content=zipped(more_stops()))
    await setup_entry(hass, empty_entry)
    hass.config.latitude, hass.config.longitude = 37.8089, -122.2781
    result = await _add(hass, empty_entry, "main oak")
    assert result["step_id"] == "pick"
    options = result["data_schema"].schema[CONF_STOP].config["options"]
    assert [(option["value"], option["label"]) for option in options] == [
        ("50001", "Main St & Oak Av (50001): 12 → City College, 99 → Airport"),
        ("50002", "Main St & Oak Way (50002): 99 → Airport"),
        ("again", "Search again"),
    ]

    # Another search, this time by number.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_STOP: "again"}
    )
    assert result["step_id"] == "user"
    assert not result["errors"]
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_STOP: "50002"}
    )
    assert result["step_id"] == "route"

    result = await _add(hass, empty_entry, "main oak")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_STOP: "50002"}
    )
    assert result["step_id"] == "route"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_ROUTE: "99"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "99 · Main St & Oak Way"
    assert result["data"] == {CONF_STOP: "50002", CONF_ROUTE: "99"}


async def test_find_nearby(
    hass: HomeAssistant, empty_entry: MockConfigEntry, service: FakeService
) -> None:
    """An empty box finds the stops near home."""
    service.answer(TIMETABLE_PATH, content=zipped(more_stops()))
    await setup_entry(hass, empty_entry)
    hass.config.latitude, hass.config.longitude = 37.8089, -122.2781
    result = await hass.config_entries.subentries.async_init(
        (empty_entry.entry_id, "stop"), context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {})
    assert result["step_id"] == "pick"
    options = result["data_schema"].schema[CONF_STOP].config["options"]
    assert [option["value"] for option in options] == [
        "50001",
        "50002",
        "51000",
        "again",
    ]


@pytest.mark.parametrize(
    ("status", "error"), [(500, "cannot_connect"), (403, "invalid_auth")]
)
async def test_no_timetable(
    hass: HomeAssistant,
    empty_entry: MockConfigEntry,
    service: FakeService,
    status: int,
    error: str,
) -> None:
    """The timetable is needed to add a stop."""
    await setup_entry(hass, empty_entry)
    service.answer(TIMETABLE_PATH, status=status)
    assert (await _add(hass, empty_entry, "50001"))["errors"] == {"base": error}


async def test_not_loaded(
    hass: HomeAssistant, empty_entry: MockConfigEntry, service: FakeService
) -> None:
    """Stops can't be added while AC Transit is off."""
    empty_entry.add_to_hass(hass)
    assert (await _add(hass, empty_entry, "50001"))["reason"] == "not_loaded"


@pytest.mark.parametrize("source", ["reauth", "reconfigure"])
async def test_new_token(
    hass: HomeAssistant, service: FakeService, entry: MockConfigEntry, source: str
) -> None:
    """The token can be replaced, whether the old one works or not."""
    if source == "reauth":
        service.answer(TIMETABLE_PATH, status=401)
    await setup_entry(hass, entry)
    service.answer(TIMETABLE_PATH, content=zipped())
    if source == "reauth":
        result = {"flow_id": hass.config_entries.flow.async_progress()[0]["flow_id"]}
    else:
        result = await entry.start_reconfigure_flow(hass)
    service.answer(CHECK_PATH, status=401)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: TOKEN}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    service.answer(CHECK_PATH, text="{}")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: TOKEN}
    )
    assert result["reason"] == f"{source}_successful"
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
