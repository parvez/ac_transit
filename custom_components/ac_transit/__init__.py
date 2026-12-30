"""AC Transit: the next and previous buses at your stops."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .cards import async_setup_cards
from .const import DOMAIN
from .coordinator import ACTransitConfigEntry, ACTransitCoordinator, async_remove_files

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.GEO_LOCATION, Platform.SENSOR]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Load the dashboard card."""
    await async_setup_cards(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ACTransitConfigEntry) -> bool:
    """Follow the buses at the stops of an entry."""
    coordinator = ACTransitCoordinator(hass, entry)
    await coordinator.async_load()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Adding or removing a stop reloads the entry.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ACTransitConfigEntry) -> bool:
    """Stop following, keeping what's known about the previous buses."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_save()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete the saved files."""
    await async_remove_files(hass, entry.entry_id)


async def _async_reload(hass: HomeAssistant, entry: ACTransitConfigEntry) -> None:
    hass.config_entries.async_schedule_reload(entry.entry_id)
