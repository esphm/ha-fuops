"""Sensors, diagnostics and logbook."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.core import Event, HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.fuops import logbook
from custom_components.fuops.const import DOMAIN, EVENT_PLAN
from custom_components.fuops.manager import FuopsManager


async def _plan(hass: HomeAssistant) -> str:
    response = await hass.services.async_call(
        DOMAIN,
        "schedule",
        {
            "when": "om 30 minutter",
            "action": "input_boolean.turn_on",
            "entity_id": "input_boolean.heater",
            "language": "nb",
        },
        blocking=True,
        return_response=True,
    )
    assert isinstance(response, dict)
    return str(response["plan_id"])


async def test_sensors(hass: HomeAssistant, manager: FuopsManager) -> None:
    assert hass.states.get("sensor.fuops_next_plan").state == "unknown"
    assert hass.states.get("sensor.fuops_next_plan").attributes["summary"] is None
    plan_id = await _plan(hass)
    active = hass.states.get("sensor.fuops_active_plans")
    assert active.state == "1"
    assert active.attributes["plans"][0]["plan_id"] == plan_id
    assert active.attributes["friendly_name"] == "FUOPS Active plans"
    next_plan = hass.states.get("sensor.fuops_next_plan")
    assert next_plan.attributes["plan_id"] == plan_id
    assert next_plan.attributes["device_class"] == "timestamp"


async def test_diagnostics_are_redacted(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    manager: FuopsManager,
    hass_client: ClientSessionGenerator,
) -> None:
    await _plan(hass)
    result = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    plan = result["plans"][0]
    assert plan["created_by_user_id"] in ("**REDACTED**", None)
    assert plan["action"] == "input_boolean.turn_on"
    assert result["started"] is True


async def test_logbook(hass: HomeAssistant, manager: FuopsManager) -> None:
    described: dict[tuple[str, str], Callable[[Event], dict[str, Any]]] = {}

    def register(
        domain: str, event_type: str, describe: Callable[[Event], dict[str, Any]]
    ) -> None:
        described[(domain, event_type)] = describe

    logbook.async_describe_events(hass, register)
    describe = described[(DOMAIN, EVENT_PLAN)]
    data = {
        "state": "cancelled",
        "summary": "Turn on: Varmepumpe",
        "reason": "test",
        "entity_id": "input_boolean.heater",
    }
    result = describe(Event(EVENT_PLAN, data))
    assert result == {
        "name": "FUOPS",
        "message": "Turn on: Varmepumpe cancelled: test",
        "entity_id": "input_boolean.heater",
    }

    await hass.config_entries.async_unload(manager.entry.entry_id)
    result = describe(Event(EVENT_PLAN, data))
    assert result["message"] == "cancelled: Turn on: Varmepumpe"
