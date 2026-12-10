"""Config flow for Parkster."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import ParksterAuthError, ParksterClient, ParksterError
from .const import (
    CONF_APP_VERSION,
    CONF_EXTEND_MINUTES,
    CONF_NOTIFY_ENABLED,
    CONF_NOTIFY_SERVICE,
    CONF_SCAN_INTERVAL,
    DEFAULT_APP_VERSION,
    DEFAULT_EXTEND_MINUTES,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {vol.Required(CONF_USERNAME): str, vol.Required(CONF_PASSWORD): str}
)


class ParksterConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Parkster."""

    VERSION = 1

    async def _validate(
        self, username: str, password: str
    ) -> tuple[dict[str, Any] | None, dict[str, str]]:
        client = ParksterClient(async_get_clientsession(self.hass), username, password)
        try:
            account = await client.login()
        except ParksterAuthError:
            return None, {"base": "invalid_auth"}
        except ParksterError:
            return None, {"base": "cannot_connect"}
        except Exception:
            _LOGGER.exception("Unexpected error during Parkster login")
            return None, {"base": "unknown"}
        if "id" not in account:
            return None, {"base": "unknown"}
        return account, {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for email and password."""
        errors: dict[str, str] = {}
        if user_input is not None:
            # Phone numbers are often typed with spaces; the app sends none.
            user_input[CONF_USERNAME] = user_input[CONF_USERNAME].replace(" ", "")
            account, errors = await self._validate(
                user_input[CONF_USERNAME], user_input[CONF_PASSWORD]
            )
            if account is not None:
                await self.async_set_unique_id(str(account["id"]))
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=user_input[CONF_USERNAME],
                    data=user_input,
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauth after the password was rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new password."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            account, errors = await self._validate(
                entry.data[CONF_USERNAME], user_input[CONF_PASSWORD]
            )
            if account is not None:
                await self.async_set_unique_id(str(account["id"]))
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            description_placeholders={"username": entry.data[CONF_USERNAME]},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Options flow."""
        return ParksterOptionsFlow()


class ParksterOptionsFlow(OptionsFlow):
    """Polling interval, extension length and the app version."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options form."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        phones = [
            SelectOptionDict(
                value=name,
                label=name.removeprefix("mobile_app_").replace("_", " ").title(),
            )
            for name in sorted(self.hass.services.async_services_for_domain("notify"))
            if name.startswith("mobile_app_")
        ]
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_NOTIFY_ENABLED,
                        default=options.get(CONF_NOTIFY_ENABLED, True),
                    ): bool,
                    vol.Optional(
                        CONF_NOTIFY_SERVICE,
                        description={
                            "suggested_value": options.get(CONF_NOTIFY_SERVICE)
                        },
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=phones, mode=SelectSelectorMode.DROPDOWN
                        )
                    ),
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): vol.All(vol.Coerce(int), vol.Range(min=5, max=120)),
                    vol.Required(
                        CONF_EXTEND_MINUTES,
                        default=options.get(
                            CONF_EXTEND_MINUTES, DEFAULT_EXTEND_MINUTES
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=240)),
                    vol.Required(
                        CONF_APP_VERSION,
                        default=options.get(CONF_APP_VERSION, DEFAULT_APP_VERSION),
                    ): str,
                }
            ),
        )
