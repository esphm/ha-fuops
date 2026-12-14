"""Plans saved by older releases keep working, and plans can share a time."""

from __future__ import annotations

from datetime import timedelta
import json
from pathlib import Path
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import async_fire_time_changed, async_mock_service

from custom_components.fuops.const import DOMAIN, STORAGE_KEY
from custom_components.fuops.manager import FuopsManager
from custom_components.fuops.models import PlanKind, PlanState

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def v021_store(hass_storage: dict[str, Any]) -> None:
    """The store exactly as v0.2.1 wrote it (an action and a reminder in 2099)."""
    hass_storage[STORAGE_KEY] = json.loads(
        (FIXTURES / "store_v0_2_1.json").read_text(encoding="utf-8")
    )


async def test_loads_a_v0_2_1_store(
    hass: HomeAssistant, v021_store: None, manager: FuopsManager
) -> None:
    action = manager.plans["01M9AHZB80GS44XWK1TVNANSW1"]
    reminder = manager.plans["01M9AHZB80GS44XWK1TVNANSW4"]
    assert action.kind is PlanKind.ACTION
    assert action.state is PlanState.SCHEDULED
    assert action.undo is None
    assert reminder.kind is PlanKind.REMINDER
    assert reminder.state is PlanState.SCHEDULED
    assert reminder.trigger is None
    assert reminder.receiver_name == "Ola"
    assert set(manager._timers) == {action.plan_id, reminder.plan_id}
    assert hass.states.get("sensor.fuops_active_plans").state == "2"


async def test_two_plans_at_the_same_time(
    hass: HomeAssistant, manager: FuopsManager, freezer: FrozenDateTimeFactory
) -> None:
    phone = async_mock_service(hass, "notify", "send_message")
    hass.states.async_set("notify.ntfy", "unknown")
    hass.config_entries.async_add_subentry(
        manager.entry,
        ConfigSubentry(
            data={"default": True, "notify_entity": "notify.ntfy"},
            subentry_type="receiver",
            title="Ola",
            unique_id=None,
        ),
    )
    when = "i morgen klokka 14:50"
    action = await hass.services.async_call(
        DOMAIN,
        "schedule",
        {
            "when": when,
            "action": "input_boolean.turn_on",
            "entity_id": "input_boolean.heater",
            "language": "nb",
        },
        blocking=True,
        return_response=True,
    )
    reminder = await hass.services.async_call(
        DOMAIN,
        "remind",
        {"when": when, "message": "Lås opp døra", "language": "nb"},
        blocking=True,
        return_response=True,
    )
    assert isinstance(action, dict)
    assert isinstance(reminder, dict)
    assert action["due"] == reminder["due"]
    freezer.move_to(action["due"])
    freezer.tick(timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert manager.plans[action["plan_id"]].state is PlanState.SUCCEEDED
    assert manager.plans[reminder["plan_id"]].state is PlanState.SUCCEEDED
    assert hass.states.get("input_boolean.heater").state == "on"
    assert len(phone) == 1
