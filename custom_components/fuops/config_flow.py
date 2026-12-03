"""Setup, reconfigure and options flows for FUOPS – Planned Actions."""

from __future__ import annotations

from typing import Any

from homeassistant.components.calendar import DOMAIN as CALENDAR_DOMAIN
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import selector
import probatio

from .const import (
    CALENDAR_MODE_MIRROR,
    CALENDAR_MODE_OWN,
    CONF_BLOCKED_ACTIONS,
    CONF_CALENDAR_ENTITY,
    CONF_CALENDAR_MODE,
    CONF_CALENDAR_NAME,
    CONF_DAYTIME_END,
    CONF_DAYTIME_RULE,
    CONF_DAYTIME_START,
    CONF_GRACE_MINUTES,
    CONF_HISTORY_DAYS,
    CONF_RETRY_COUNT,
    CONF_RETRY_DELAYS,
    CONF_ROUTE_DELAYED,
    CONF_VERIFY_TIMEOUT,
    DEFAULT_BLOCKED_ACTIONS,
    DEFAULT_CALENDAR_NAME,
    DEFAULT_DAYTIME_END,
    DEFAULT_DAYTIME_START,
    DEFAULT_GRACE_MINUTES,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_RETRY_COUNT,
    DEFAULT_RETRY_DELAYS,
    DEFAULT_ROUTE_DELAYED,
    DEFAULT_VERIFY_TIMEOUT,
    DOMAIN,
)
from .mirror import calendar_entity, is_writable

TITLE = "FUOPS"


def _own_schema(default: str) -> probatio.Schema:
    return probatio.Schema(
        {
            probatio.Required(
                CONF_CALENDAR_NAME, default=default
            ): selector.TextSelector()
        }
    )


def _mirror_schema(default: str | None) -> probatio.Schema:
    key = (
        probatio.Required(CONF_CALENDAR_ENTITY, default=default)
        if default
        else probatio.Required(CONF_CALENDAR_ENTITY)
    )
    return probatio.Schema(
        {
            key: selector.EntitySelector(
                selector.EntitySelectorConfig(domain=CALENDAR_DOMAIN)
            )
        }
    )


class FuopsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Choose where plans are shown: an own calendar, or an existing one."""

    VERSION = 1
    MINOR_VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> FuopsOptionsFlow:
        """Return the options flow."""
        return FuopsOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask which calendar to use."""
        return self.async_show_menu(
            step_id="user", menu_options=[CALENDAR_MODE_OWN, CALENDAR_MODE_MIRROR]
        )

    async def async_step_own(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Create the FUOPS calendar with a name the user picks."""
        if user_input is not None:
            return self.async_create_entry(title=TITLE, data=_own_data(user_input))
        return self.async_show_form(
            step_id="own", data_schema=_own_schema(DEFAULT_CALENDAR_NAME)
        )

    async def async_step_mirror(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Use a calendar that can create and delete events."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if is_writable(
                calendar_entity(self.hass, user_input[CONF_CALENDAR_ENTITY])
            ):
                return self.async_create_entry(
                    title=TITLE, data=_mirror_data(user_input)
                )
            errors[CONF_CALENDAR_ENTITY] = "calendar_not_writable"
        return self.async_show_form(
            step_id="mirror", data_schema=_mirror_schema(None), errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the calendar choice."""
        return self.async_show_menu(
            step_id="reconfigure",
            menu_options=["reconfigure_own", "reconfigure_mirror"],
        )

    async def async_step_reconfigure_own(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Switch to, or rename, the FUOPS calendar."""
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            return self.async_update_reload_and_abort(entry, data=_own_data(user_input))
        return self.async_show_form(
            step_id="reconfigure_own",
            data_schema=_own_schema(
                entry.data.get(CONF_CALENDAR_NAME, DEFAULT_CALENDAR_NAME)
            ),
        )

    async def async_step_reconfigure_mirror(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Switch to, or change, the mirrored calendar."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            if is_writable(
                calendar_entity(self.hass, user_input[CONF_CALENDAR_ENTITY])
            ):
                return self.async_update_reload_and_abort(
                    entry, data=_mirror_data(user_input)
                )
            errors[CONF_CALENDAR_ENTITY] = "calendar_not_writable"
        return self.async_show_form(
            step_id="reconfigure_mirror",
            data_schema=_mirror_schema(entry.data.get(CONF_CALENDAR_ENTITY)),
            errors=errors,
        )


def _own_data(user_input: dict[str, Any]) -> dict[str, Any]:
    name = str(user_input[CONF_CALENDAR_NAME]).strip() or DEFAULT_CALENDAR_NAME
    return {CONF_CALENDAR_MODE: CALENDAR_MODE_OWN, CONF_CALENDAR_NAME: name}


def _mirror_data(user_input: dict[str, Any]) -> dict[str, Any]:
    return {
        CONF_CALENDAR_MODE: CALENDAR_MODE_MIRROR,
        CONF_CALENDAR_ENTITY: user_input[CONF_CALENDAR_ENTITY],
    }


def _number(
    minimum: int, maximum: int, unit: str | None = None
) -> selector.NumberSelector:
    config = selector.NumberSelectorConfig(
        min=minimum, max=maximum, step=1, mode=selector.NumberSelectorMode.BOX
    )
    if unit:
        config["unit_of_measurement"] = unit
    return selector.NumberSelector(config)


def parse_delays(text: str) -> list[int]:
    """Parse "1, 5, 15" into minutes; raise ValueError if not valid."""
    delays = [int(part) for part in text.replace(";", ",").split(",") if part.strip()]
    if not delays or any(delay < 1 for delay in delays):
        raise ValueError(text)
    return delays


class FuopsOptionsFlow(OptionsFlowWithReload):
    """Retries, grace period, result check, history, daytime rule, blocked actions."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show and save the options."""
        options = dict(self.config_entry.options)
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                delays = parse_delays(user_input[CONF_RETRY_DELAYS])
            except ValueError:
                errors[CONF_RETRY_DELAYS] = "invalid_delays"
            if user_input[CONF_DAYTIME_START] > user_input[CONF_DAYTIME_END]:
                errors[CONF_DAYTIME_END] = "invalid_window"
            blocked = [
                pattern.strip().lower()
                for pattern in user_input.get(CONF_BLOCKED_ACTIONS, [])
                if pattern.strip()
            ]
            if any(" " in pattern or "." not in pattern for pattern in blocked):
                errors[CONF_BLOCKED_ACTIONS] = "invalid_pattern"
            if not errors:
                return self.async_create_entry(
                    data={
                        CONF_RETRY_COUNT: int(user_input[CONF_RETRY_COUNT]),
                        CONF_RETRY_DELAYS: delays,
                        CONF_GRACE_MINUTES: int(user_input[CONF_GRACE_MINUTES]),
                        CONF_VERIFY_TIMEOUT: int(user_input[CONF_VERIFY_TIMEOUT]),
                        CONF_HISTORY_DAYS: int(user_input[CONF_HISTORY_DAYS]),
                        CONF_DAYTIME_RULE: user_input[CONF_DAYTIME_RULE],
                        CONF_DAYTIME_START: user_input[CONF_DAYTIME_START],
                        CONF_DAYTIME_END: user_input[CONF_DAYTIME_END],
                        CONF_BLOCKED_ACTIONS: blocked,
                        CONF_ROUTE_DELAYED: user_input[CONF_ROUTE_DELAYED],
                    }
                )
            options |= user_input

        delays_text = options.get(CONF_RETRY_DELAYS, DEFAULT_RETRY_DELAYS)
        if not isinstance(delays_text, str):
            delays_text = ", ".join(str(delay) for delay in delays_text)
        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_RETRY_COUNT,
                    default=options.get(CONF_RETRY_COUNT, DEFAULT_RETRY_COUNT),
                ): _number(0, 10),
                probatio.Required(CONF_RETRY_DELAYS, default=delays_text): (
                    selector.TextSelector()
                ),
                probatio.Required(
                    CONF_GRACE_MINUTES,
                    default=options.get(CONF_GRACE_MINUTES, DEFAULT_GRACE_MINUTES),
                ): _number(0, 1440, "min"),
                probatio.Required(
                    CONF_VERIFY_TIMEOUT,
                    default=options.get(CONF_VERIFY_TIMEOUT, DEFAULT_VERIFY_TIMEOUT),
                ): _number(0, 600, "s"),
                probatio.Required(
                    CONF_HISTORY_DAYS,
                    default=options.get(CONF_HISTORY_DAYS, DEFAULT_HISTORY_DAYS),
                ): _number(1, 365, "d"),
                probatio.Required(
                    CONF_DAYTIME_RULE, default=options.get(CONF_DAYTIME_RULE, True)
                ): selector.BooleanSelector(),
                probatio.Required(
                    CONF_DAYTIME_START,
                    default=options.get(CONF_DAYTIME_START, DEFAULT_DAYTIME_START),
                ): selector.TimeSelector(),
                probatio.Required(
                    CONF_DAYTIME_END,
                    default=options.get(CONF_DAYTIME_END, DEFAULT_DAYTIME_END),
                ): selector.TimeSelector(),
                probatio.Optional(
                    CONF_BLOCKED_ACTIONS,
                    default=list(
                        options.get(CONF_BLOCKED_ACTIONS, DEFAULT_BLOCKED_ACTIONS)
                    ),
                ): selector.TextSelector(selector.TextSelectorConfig(multiple=True)),
                probatio.Required(
                    CONF_ROUTE_DELAYED,
                    default=options.get(CONF_ROUTE_DELAYED, DEFAULT_ROUTE_DELAYED),
                ): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
