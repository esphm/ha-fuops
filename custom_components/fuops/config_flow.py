"""Setup, reconfigure and options flows for FUOPS – Planned Actions."""

from __future__ import annotations

from typing import Any

from homeassistant.components.calendar import DOMAIN as CALENDAR_DOMAIN
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryFlow,
    OptionsFlowWithReload,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME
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
    CONF_DEFAULT,
    CONF_DEVICES,
    CONF_EXTRA_DATA,
    CONF_GRACE_MINUTES,
    CONF_HISTORY_DAYS,
    CONF_NOTIFY_ACTION,
    CONF_NOTIFY_ENTITY,
    CONF_REMINDER_GRACE,
    CONF_RETRY_COUNT,
    CONF_RETRY_DELAYS,
    CONF_ROUTE_DELAYED,
    CONF_SCRIPT,
    CONF_USERS,
    CONF_VERIFY_TIMEOUT,
    DEFAULT_BLOCKED_ACTIONS,
    DEFAULT_CALENDAR_NAME,
    DEFAULT_DAYTIME_END,
    DEFAULT_DAYTIME_START,
    DEFAULT_GRACE_MINUTES,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_REMINDER_GRACE,
    DEFAULT_RETRY_COUNT,
    DEFAULT_RETRY_DELAYS,
    DEFAULT_ROUTE_DELAYED,
    DEFAULT_VERIFY_TIMEOUT,
    DOMAIN,
    SUBENTRY_RECEIVER,
)
from .mirror import calendar_entity, is_writable
from .receivers import user_options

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

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return the subentry types: reminder receivers."""
        return {SUBENTRY_RECEIVER: ReceiverSubentryFlow}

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
                        CONF_REMINDER_GRACE: int(user_input[CONF_REMINDER_GRACE]),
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
                    CONF_REMINDER_GRACE,
                    default=options.get(CONF_REMINDER_GRACE, DEFAULT_REMINDER_GRACE),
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


class ReceiverSubentryFlow(ConfigSubentryFlow):
    """Add or change a reminder receiver."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a receiver."""
        return await self._async_form("user", user_input, None)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change a receiver."""
        return await self._async_form(
            "reconfigure", user_input, self._get_reconfigure_subentry()
        )

    async def _async_form(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
        current: ConfigSubentry | None,
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        values: dict[str, Any] = dict(current.data) if current else {}
        if current:
            values[CONF_NAME] = current.title
        if user_input is not None:
            values = dict(user_input)
            errors = self._validate(user_input, current)
            if not errors:
                data = {
                    key: user_input[key]
                    for key in (
                        CONF_NOTIFY_ENTITY,
                        CONF_NOTIFY_ACTION,
                        CONF_SCRIPT,
                        CONF_EXTRA_DATA,
                    )
                    if user_input.get(key)
                }
                data[CONF_USERS] = list(user_input.get(CONF_USERS) or [])
                data[CONF_DEVICES] = list(user_input.get(CONF_DEVICES) or [])
                data[CONF_DEFAULT] = bool(user_input.get(CONF_DEFAULT, False))
                title = str(user_input[CONF_NAME]).strip()
                if current is None:
                    return self.async_create_entry(title=title, data=data)
                return self.async_update_and_abort(
                    self._get_entry(), current, title=title, data=data
                )
        users = await self.hass.auth.async_get_users()
        schema = probatio.Schema(
            {
                probatio.Required(CONF_NAME): selector.TextSelector(),
                probatio.Optional(CONF_NOTIFY_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="notify")
                ),
                probatio.Optional(CONF_NOTIFY_ACTION): selector.TextSelector(),
                probatio.Optional(CONF_EXTRA_DATA): selector.ObjectSelector(),
                probatio.Optional(CONF_SCRIPT): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="script")
                ),
                probatio.Optional(CONF_USERS): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=user_options(users),
                        multiple=True,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                probatio.Optional(CONF_DEVICES): selector.DeviceSelector(
                    selector.DeviceSelectorConfig(multiple=True)
                ),
                probatio.Optional(CONF_DEFAULT, default=False): (
                    selector.BooleanSelector()
                ),
            }
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(schema, values),
            errors=errors,
        )

    def _validate(
        self, user_input: dict[str, Any], current: ConfigSubentry | None
    ) -> dict[str, str]:
        errors: dict[str, str] = {}
        name = str(user_input.get(CONF_NAME, "")).strip()
        entry = self._get_entry()
        others = [
            subentry
            for subentry in entry.get_subentries_of_type(SUBENTRY_RECEIVER)
            if current is None or subentry.subentry_id != current.subentry_id
        ]
        if not name:
            errors[CONF_NAME] = "name_required"
        elif any(other.title.casefold() == name.casefold() for other in others):
            errors[CONF_NAME] = "name_taken"
        deliveries = [
            key
            for key in (CONF_NOTIFY_ENTITY, CONF_NOTIFY_ACTION, CONF_SCRIPT)
            if user_input.get(key)
        ]
        if len(deliveries) != 1:
            errors["base"] = "one_delivery"
        elif action := user_input.get(CONF_NOTIFY_ACTION):
            domain, _, service = str(action).partition(".")
            if domain != "notify" or not self.hass.services.has_service(
                domain, service
            ):
                errors[CONF_NOTIFY_ACTION] = "notify_action_not_found"
        if user_input.get(CONF_EXTRA_DATA) and not user_input.get(CONF_NOTIFY_ACTION):
            errors[CONF_EXTRA_DATA] = "data_needs_notify_action"
        if user_input.get(CONF_DEFAULT) and any(
            other.data.get(CONF_DEFAULT) for other in others
        ):
            errors[CONF_DEFAULT] = "default_taken"
        return errors
