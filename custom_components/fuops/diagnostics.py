"""Diagnostics: settings and plans, without who asked or what was said."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

if TYPE_CHECKING:
    from . import FuopsConfigEntry


TO_REDACT = {"created_by_user_id", "context_id", "utterance"}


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
        "plans": [
            async_redact_data(plan.as_dict(), TO_REDACT)
            for plan in manager.plans.values()
        ],
    }
