"""Config and options flows for Techem Denmark."""

from __future__ import annotations

from datetime import date
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    DateSelector,
    DateSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.util import dt as dt_util

from .api import TechemAuthError, TechemClient, TechemConnectionError
from .const import (
    CONF_ACONTO_MONTHLY,
    CONF_BILLING_START,
    CONF_FIXED_DAILY_COST,
    CONF_PRICE_PER_UNIT,
    CONF_PRICING_ENABLED,
    CONF_STATISTICS_START,
    CONF_TENANCY_ID,
    DOMAIN,
)


def _as_date(value: Any) -> date:
    """Convert a date-selector value to a date."""
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _default_statistics_start(today: date) -> date:
    """Return the most recent 1 April that is not in the future."""
    start = date(today.year, 4, 1)
    if start > today:
        return date(today.year - 1, 4, 1)
    return start


class TechemConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up a Techem account and tenancy."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize flow state."""
        self._account: dict[str, str] = {}
        self._tenancies: dict[str, str] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect credentials and optionally a tenancy ID."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._account = {
                "email": str(user_input["email"]).strip(),
                "password": str(user_input["password"]),
            }
            manual_id = str(user_input.get(CONF_TENANCY_ID, "")).strip()
            try:
                client = TechemClient(
                    async_get_clientsession(self.hass),
                    self._account["email"],
                    self._account["password"],
                )
                await client.async_login()
                if manual_id:
                    return await self._async_select_tenancy(manual_id)
            except TechemAuthError:
                errors["base"] = "invalid_auth"
            except TechemConnectionError:
                errors["base"] = "cannot_connect"
            else:
                try:
                    tenancies = await client.async_get_tenancies()
                except TechemAuthError:
                    return await self.async_step_manual_tenancy()
                except TechemConnectionError:
                    return await self.async_step_manual_tenancy()
                else:
                    self._tenancies = {
                        str(item.get("id") or item.get("tenancy_id")):
                        str(item.get("name") or item.get("address") or item.get("id") or item.get("tenancy_id"))
                        for item in tenancies
                        if item.get("id") is not None or item.get("tenancy_id") is not None
                    }
                    if len(self._tenancies) == 1:
                        return await self._async_select_tenancy(next(iter(self._tenancies)))
                    if len(self._tenancies) > 1:
                        return await self.async_step_select_tenancy()
                    return await self.async_step_manual_tenancy()

        schema = vol.Schema(
            {
                vol.Required("email"): str,
                vol.Required("password"): str,
                vol.Optional(CONF_TENANCY_ID): str,
            }
        )
        return self.async_show_form(
            step_id="user", data_schema=schema, errors=errors
        )

    async def async_step_select_tenancy(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user choose among discovered tenancies."""
        if user_input is not None:
            return await self._async_select_tenancy(str(user_input[CONF_TENANCY_ID]))

        schema = vol.Schema(
            {
                vol.Required(CONF_TENANCY_ID): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            {"value": tenancy_id, "label": name}
                            for tenancy_id, name in self._tenancies.items()
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                )
            }
        )
        return self.async_show_form(step_id="select_tenancy", data_schema=schema)

    async def async_step_manual_tenancy(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a tenancy ID when automatic lookup is unavailable."""
        if user_input is not None:
            return await self._async_select_tenancy(str(user_input[CONF_TENANCY_ID]).strip())
        return self.async_show_form(
            step_id="manual_tenancy",
            data_schema=vol.Schema({vol.Required(CONF_TENANCY_ID): str}),
        )

    async def _async_select_tenancy(self, tenancy_id: str) -> ConfigFlowResult:
        """Reserve this tenancy and proceed to date settings."""
        await self.async_set_unique_id(tenancy_id)
        self._abort_if_unique_id_configured()
        self._account[CONF_TENANCY_ID] = tenancy_id
        return await self.async_step_periods()

    async def async_step_periods(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure the billing-year and long-term-statistics start dates."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                statistics_start = _as_date(user_input[CONF_STATISTICS_START])
                if statistics_start > dt_util.now().date():
                    raise ValueError("Statistics start date cannot be in the future")
                options = {
                    CONF_BILLING_START: _as_date(user_input[CONF_BILLING_START]).isoformat(),
                    CONF_STATISTICS_START: statistics_start.isoformat(),
                }
            except (KeyError, TypeError, ValueError):
                errors["base"] = "invalid_date"
            else:
                return self.async_create_entry(
                    title=f"Techem ({self._account[CONF_TENANCY_ID]})",
                    data=self._account,
                    options=options,
                )

        default_start = _default_statistics_start(dt_util.now().date())
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_BILLING_START, default=default_start.isoformat()
                ): DateSelector(DateSelectorConfig()),
                vol.Required(
                    CONF_STATISTICS_START, default=default_start.isoformat()
                ): DateSelector(DateSelectorConfig()),
            }
        )
        return self.async_show_form(
            step_id="periods", data_schema=schema, errors=errors
        )

    async def async_step_reauth(
        self, _entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication for an existing entry."""
        self._get_reauth_entry()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Accept updated credentials and reload the entry."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            client = TechemClient(
                async_get_clientsession(self.hass),
                str(entry.data["email"]),
                str(user_input["password"]),
            )
            try:
                await client.async_login()
            except TechemAuthError:
                errors["base"] = "invalid_auth"
            except TechemConnectionError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={"password": str(user_input["password"])},
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required("password"): str}),
            errors=errors,
            description_placeholders={"email": str(entry.data["email"])},
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> OptionsFlowWithReload:
        """Create the options flow."""
        return TechemOptionsFlow()


class TechemOptionsFlow(OptionsFlowWithReload):
    """Manage optional heating-price estimates."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure optional price rates."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                statistics_start = _as_date(user_input[CONF_STATISTICS_START])
                if statistics_start > dt_util.now().date():
                    raise ValueError("Statistics start date cannot be in the future")
            except (KeyError, TypeError, ValueError):
                errors["base"] = "invalid_date"
            else:
                return self.async_create_entry(
                    title="",
                    data={
                        **self.config_entry.options,
                        **user_input,
                        CONF_STATISTICS_START: statistics_start.isoformat(),
                    },
                )

        current = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_STATISTICS_START,
                    default=current.get(
                        CONF_STATISTICS_START,
                        _default_statistics_start(dt_util.now().date()).isoformat(),
                    ),
                ): DateSelector(DateSelectorConfig()),
                vol.Required(
                    CONF_PRICING_ENABLED,
                    default=current.get(CONF_PRICING_ENABLED, False),
                ): bool,
                vol.Required(
                    CONF_PRICE_PER_UNIT,
                    default=current.get(CONF_PRICE_PER_UNIT, 0.0),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0, step=0.01, mode=NumberSelectorMode.BOX
                    )
                ),
                vol.Required(
                    CONF_FIXED_DAILY_COST,
                    default=current.get(CONF_FIXED_DAILY_COST, 0.0),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0, step=0.01, mode=NumberSelectorMode.BOX
                    )
                ),
                vol.Required(
                    CONF_ACONTO_MONTHLY,
                    default=current.get(CONF_ACONTO_MONTHLY, 0.0),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0, step=0.01, mode=NumberSelectorMode.BOX
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="init", data_schema=schema, errors=errors
        )
