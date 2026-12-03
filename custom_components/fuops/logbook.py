"""Logbook entries for plan events."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.logbook import (
    LOGBOOK_ENTRY_ENTITY_ID,
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
)
from homeassistant.core import Event, HomeAssistant, callback

from .const import DOMAIN, EVENT_PLAN
from .services import get_manager


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[[str, str, Callable[[Event], dict[str, Any]]], None],
) -> None:
    """Describe FUOPS plan events."""

    @callback
    def describe(event: Event) -> dict[str, Any]:
        data = event.data
        key = f"logbook_{data['state']}"
        try:
            text = get_manager(hass).notifier.text(
                key, summary=data["summary"], reason=data.get("reason") or ""
            )
        except Exception:  # noqa: BLE001 - not loaded: show the raw state
            text = f"{data['state']}: {data['summary']}"
        return {
            LOGBOOK_ENTRY_NAME: "FUOPS",
            LOGBOOK_ENTRY_MESSAGE: text,
            LOGBOOK_ENTRY_ENTITY_ID: data.get("entity_id"),
        }

    async_describe_event(DOMAIN, EVENT_PLAN, describe)
