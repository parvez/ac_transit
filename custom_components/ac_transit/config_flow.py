"""Setting up AC Transit: first the token, then each stop."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_TOKEN
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import ACTransitClient, ApiAuthError, ApiError
from .const import CONF_ROUTE, CONF_STOP, DOMAIN, SUBENTRY_STOP
from .timetable import Stop, TimetableError

_LOGGER = logging.getLogger(__name__)

ALL_ROUTES = "all"
REGISTER_URL = "https://api.actransit.org/transit"

TOKEN_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_TOKEN): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        )
    }
)


class ACTransitConfigFlow(ConfigFlow, domain=DOMAIN):
    """Asks for the token."""

    VERSION = 1

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return what can be added to the entry: stops."""
        return {SUBENTRY_STOP: StopFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up AC Transit."""
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            if not (errors := await self._async_check(token)):
                return self.async_create_entry(
                    title="AC Transit", data={CONF_TOKEN: token}
                )
        return self._show_token_form("user", errors)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """AC Transit refused the token."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new token."""
        return await self._async_replace_token(
            "reauth_confirm", user_input, "reauth_successful"
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the token."""
        return await self._async_replace_token(
            "reconfigure", user_input, "reconfigure_successful"
        )

    async def _async_replace_token(
        self, step_id: str, user_input: dict[str, Any] | None, done: str
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            if not (errors := await self._async_check(token)):
                entry = self.hass.config_entries.async_entries(DOMAIN)[0]
                changed = self.hass.config_entries.async_update_entry(
                    entry, data={**entry.data, CONF_TOKEN: token}
                )
                # A loaded entry reloads itself when it changes.
                if not (changed and entry.update_listeners):
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_abort(reason=done)
        return self._show_token_form(step_id, errors)

    def _show_token_form(self, step_id: str, errors: dict[str, str]):
        return self.async_show_form(
            step_id=step_id,
            data_schema=TOKEN_SCHEMA,
            errors=errors,
            description_placeholders={"register_url": REGISTER_URL},
        )

    async def _async_check(self, token: str) -> dict[str, str]:
        client = ACTransitClient(async_get_clientsession(self.hass), token)
        try:
            await client.async_check_token()
        except ApiAuthError:
            return {"base": "invalid_auth"}
        except ApiError as err:
            _LOGGER.warning("Couldn't check the token: %s", err)
            return {"base": "cannot_connect"}
        return {}


class StopFlow(ConfigSubentryFlow):
    """Adds a stop."""

    _stop: Stop

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Ask for the stop's number."""
        entry = self._get_entry()
        if entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")
        errors: dict[str, str] = {}
        if user_input is not None:
            number = user_input[CONF_STOP].strip().lstrip("#")
            try:
                stop = await entry.runtime_data.async_find_stop(number)
            except ApiAuthError:
                errors["base"] = "invalid_auth"
            except (ApiError, TimetableError) as err:
                _LOGGER.warning("Couldn't look up stop %s: %s", number, err)
                errors["base"] = "cannot_connect"
            else:
                if stop is None:
                    errors[CONF_STOP] = "unknown_stop"
                elif not stop.visits:
                    errors[CONF_STOP] = "no_buses"
                else:
                    self._stop = stop
                    return await self.async_step_route()
        schema = vol.Schema({vol.Required(CONF_STOP): TextSelector()})
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_route(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Ask which route to follow."""
        stop = self._stop
        directions = stop.directions()
        if user_input is not None:
            choice = user_input[CONF_ROUTE]
            unique_id = f"{stop.number}_{choice}"
            if any(
                subentry.unique_id == unique_id
                for subentry in self._get_entry().subentries.values()
            ):
                return self.async_abort(reason="already_configured")
            route = None if choice == ALL_ROUTES else choice
            return self.async_create_entry(
                title=f"{route} · {stop.name}" if route else stop.name,
                data={CONF_STOP: stop.number, CONF_ROUTE: route},
                unique_id=unique_id,
            )
        options = [
            SelectOptionDict(
                value=route, label=f"{route} → {' / '.join(filter(None, served))}"
            )
            for route, served in directions.items()
        ]
        if len(options) > 1:
            options.append(SelectOptionDict(value=ALL_ROUTES, label="All routes"))
        return self.async_show_form(
            step_id="route",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_ROUTE, default=options[0]["value"]
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=options, mode=SelectSelectorMode.LIST
                        )
                    )
                }
            ),
            description_placeholders={"stop": stop.name},
        )
