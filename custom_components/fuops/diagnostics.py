"""Diagnostics: settings and plans, without who asked or what was said."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .receivers import receivers

if TYPE_CHECKING:
    from . import FuopsConfigEntry


TO_REDACT = {"created_by_user_id", "context_id", "utterance"}
# Reminder texts can be private.
TO_REDACT_REMINDER = TO_REDACT | {"message", "title", "summary", "person_name"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: FuopsConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for the config entry."""
    manager = entry.runtime_data.manager
    return {
        "data": dict(entry.data),
        "options": dict(entry.options),
        "started": manager.started,
        "timers": len(manager._timers),  # noqa: SLF001
        "receivers": [
            {
                "name": receiver.name,
                "delivery": receiver.delivery,
                "linked_users": len(receiver.users),
                "linked_devices": len(receiver.devices),
                "default": receiver.default,
            }
            for receiver in receivers(entry)
        ],
        "plans": [
            async_redact_data(
                plan.as_dict(), TO_REDACT_REMINDER if plan.is_reminder else TO_REDACT
            )
            for plan in manager.plans.values()
        ],
    }
