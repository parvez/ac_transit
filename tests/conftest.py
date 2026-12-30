"""Fixtures for AC Transit tests."""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import habluetooth.util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.const import CONF_TOKEN
from homeassistant.core import HomeAssistant

from custom_components.ac_transit.api import (
    ALERTS_PATH,
    BASE_URL,
    CHECK_PATH,
    TIMETABLE_PATH,
    TRIP_UPDATES_PATH,
    VEHICLES_PATH,
)
from custom_components.ac_transit.const import CONF_ROUTE, CONF_STOP, DOMAIN

from .feeds import STOP, alerts, at, updates, vehicles, zipped

# habluetooth 10 swapped recover_adapter for recover_adapter_with_result, but
# the test package still patches the old name, so every test errored. Remove
# both parts once a newer test package includes home-assistant/core#199287.
if not hasattr(habluetooth.util, "recover_adapter"):
    habluetooth.util.recover_adapter = habluetooth.util.recover_adapter_with_result


@pytest.fixture(autouse=True, scope="session")
def mock_bluetooth_recovery() -> Generator[None]:
    """Stop real Bluetooth adapter resets on habluetooth 10, as on 9."""
    with patch("habluetooth.util.recover_adapter_with_result", create=True):
        yield


TOKEN = "secret-token-123"
SENSOR = "sensor.12_main_st_oak_av_next_bus"
NOW = at("2026-12-30", "12:54")


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from custom_components."""


@pytest.fixture(autouse=True)
def storage(tmp_path: Path) -> Generator[Path]:
    """Keep the timetable out of the test package's configuration folder."""
    with patch(
        "custom_components.ac_transit.coordinator.STORAGE_DIR", str(tmp_path / "st")
    ):
        yield tmp_path / "st"


class FakeService:
    """AC Transit's web service, with answers that tests can change."""

    def __init__(self, mocker: AiohttpClientMocker) -> None:
        self.mocker = mocker
        self.answers: dict[str, dict[str, Any]] = {
            CHECK_PATH: {"text": "{}"},
            TIMETABLE_PATH: {"content": zipped()},
            TRIP_UPDATES_PATH: {"content": updates(NOW)},
            ALERTS_PATH: {"content": alerts()},
            VEHICLES_PATH: {"content": vehicles()},
        }
        self._apply()

    def answer(self, path: str, **answer: Any) -> None:
        """Change what the service answers for a path."""
        self.answers[path] = answer
        self._apply()

    def _apply(self) -> None:
        calls = list(self.mocker.mock_calls)
        self.mocker.clear_requests()
        self.mocker.mock_calls.extend(calls)
        for path, answer in self.answers.items():
            self.mocker.get(f"{BASE_URL}/{path}", params={"token": TOKEN}, **answer)

    def count(self, path: str) -> int:
        """Return how often a path was read."""
        return sum(
            call[1].path == f"/transit/{path}" for call in self.mocker.mock_calls
        )


@pytest.fixture
async def service(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> FakeService:
    """Replace AC Transit's web service, at a fixed time."""
    await hass.config.async_set_time_zone("America/Los_Angeles")
    freezer.move_to(NOW)
    return FakeService(aioclient_mock)


@pytest.fixture
def entry() -> MockConfigEntry:
    """Return an entry with one stop."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="AC Transit",
        data={CONF_TOKEN: TOKEN},
        subentries_data=[
            ConfigSubentryData(
                data={CONF_STOP: STOP, CONF_ROUTE: "12"},
                subentry_type="stop",
                title="12 · Main St & Oak Av",
                unique_id=f"{STOP}_12",
            )
        ],
    )


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> bool:
    """Add and set up an entry."""
    entry.add_to_hass(hass)
    result = await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return result


async def go_to(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, moment: datetime
) -> None:
    """Move the clock and let the integration update."""
    freezer.move_to(moment)
    async_fire_time_changed(hass, moment)
    await hass.async_block_till_done(wait_background_tasks=True)
