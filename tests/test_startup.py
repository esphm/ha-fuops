"""Restarts, renames, removed entities, Repairs, history and the store."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.components.repairs import (
    process_repair_fix_flow,
    start_repair_fix_flow,
)
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.fuops.const import DOMAIN, STORAGE_KEY
from custom_components.fuops.manager import FuopsManager
from custom_components.fuops.models import PlanState
from custom_components.fuops.store import PlanStore


def stored_plan(plan_id: str, state: str, due: Any, **extra: Any) -> dict[str, Any]:
    now = dt_util.utcnow()
    return {
        "plan_id": plan_id,
        "created_at": (now - timedelta(hours=1)).isoformat(),
        "created_by_user_id": None,
        "context_id": None,
        "source": "service",
        "when_text": "om litt",
        "due_utc": due.isoformat(),
        "action": "input_boolean.turn_on",
        "targets": [{"entity_id": "input_boolean.heater", "registry_id": None}],
        "data": {},
        "expected": {
            "states": None,
            "not_states": ["off"],
            "attribute": None,
            "value": None,
        },
        "summary": "Turn on: Varmepumpe",
        "state": state,
        **extra,
    }


@pytest.fixture
def stored(hass_storage: dict[str, Any]) -> dict[str, Any]:
    now = dt_util.utcnow()
    hass_storage[STORAGE_KEY] = {
        "version": 1,
        "minor_version": 1,
        "key": STORAGE_KEY,
        "data": {
            "plans": [
                stored_plan("future", "scheduled", now + timedelta(hours=1)),
                stored_plan("grace", "scheduled", now - timedelta(minutes=2)),
                stored_plan("missed", "scheduled", now - timedelta(minutes=20)),
                stored_plan("running", "running", now - timedelta(minutes=1)),
                stored_plan(
                    "old",
                    "succeeded",
                    now - timedelta(days=40),
                    finished_at=(now - timedelta(days=40)).isoformat(),
                ),
                {"plan_id": "broken"},
            ]
        },
    }
    return hass_storage


async def test_startup_cases(
    hass: HomeAssistant,
    stored: dict[str, Any],
    manager: FuopsManager,
    notifications: dict[str, tuple[str, str]],
) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)
    plans = manager.plans
    assert plans["future"].state is PlanState.SCHEDULED
    assert plans["grace"].state is PlanState.SUCCEEDED
    assert plans["missed"].state is PlanState.MISSED
    assert plans["running"].state is PlanState.UNKNOWN
    assert "old" not in plans
    assert "broken" not in plans
    assert notifications["fuops_missed"][0] == "Planned action missed"
    assert "NOT run" in notifications["fuops_missed"][1]
    assert notifications["fuops_running"][0] == "Planned action result unknown"
    assert notifications["fuops_grace"][0] == "Planned action done"

    saved = stored[STORAGE_KEY]["data"]["plans"]
    assert {plan["plan_id"]: plan["state"] for plan in saved}["running"] == "unknown"


async def test_unload_stops_timers(
    hass: HomeAssistant,
    stored: dict[str, Any],
    entry: MockConfigEntry,
    manager: FuopsManager,
    freezer: FrozenDateTimeFactory,
) -> None:
    assert manager._timers
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert manager._timers == {}
    freezer.tick(timedelta(hours=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert manager.plans["future"].state is PlanState.SCHEDULED

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.runtime_data.manager.plans["future"].state is PlanState.MISSED


async def test_rename_is_followed(
    hass: HomeAssistant,
    manager: FuopsManager,
    entity_registry: er.EntityRegistry,
    freezer: FrozenDateTimeFactory,
) -> None:
    response = await hass.services.async_call(
        DOMAIN,
        "schedule",
        {
            "when": "om 5 minutter",
            "action": "input_boolean.turn_on",
            "entity_id": "input_boolean.heater",
            "language": "nb",
        },
        blocking=True,
        return_response=True,
    )
    plan = manager.plans[response["plan_id"]]
    assert plan.targets[0].registry_id is not None

    entity_registry.async_update_entity(
        "input_boolean.heater", new_entity_id="input_boolean.varmepumpe"
    )
    await hass.async_block_till_done()
    assert plan.entity_ids == ["input_boolean.varmepumpe"]

    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert plan.state is PlanState.SUCCEEDED
    assert hass.states.get("input_boolean.varmepumpe").state == "on"


async def test_removed_entity_raises_a_repair(
    hass: HomeAssistant,
    manager: FuopsManager,
    entity_registry: er.EntityRegistry,
    issue_registry: ir.IssueRegistry,
    hass_client: ClientSessionGenerator,
    notifications: dict[str, tuple[str, str]],
) -> None:
    assert await __import__("homeassistant.setup").setup.async_setup_component(
        hass, "repairs", {}
    )
    response = await hass.services.async_call(
        DOMAIN,
        "schedule",
        {
            "when": "om 5 minutter",
            "action": "input_boolean.turn_on",
            "entity_id": "input_boolean.heater",
            "language": "nb",
        },
        blocking=True,
        return_response=True,
    )
    plan_id = response["plan_id"]
    entity_registry.async_remove("input_boolean.heater")
    await hass.async_block_till_done()

    issue_id = f"target_missing_{plan_id}"
    issue = issue_registry.async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.is_fixable
    assert notifications[f"fuops_{plan_id}"][0] == "Planned action needs attention"

    client = await hass_client()
    flow = await start_repair_fix_flow(client, DOMAIN, issue_id)
    assert flow["step_id"] == "confirm"
    result = await process_repair_fix_flow(client, flow["flow_id"])
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert manager.plans[plan_id].state is PlanState.CANCELLED
    assert issue_registry.async_get_issue(DOMAIN, issue_id) is None
    assert notifications[f"fuops_{plan_id}"][0] == "Planned action cancelled"


async def test_missing_target_fails_without_retry(
    hass: HomeAssistant,
    stored: dict[str, Any],
    hass_storage: dict[str, Any],
    manager: FuopsManager,
    issue_registry: ir.IssueRegistry,
) -> None:
    plan = manager.plans["future"]
    plan.targets[0].entity_id = "input_boolean.gone"
    plan.targets[0].registry_id = None
    manager._check_all_targets()
    assert issue_registry.async_get_issue(DOMAIN, "target_missing_future")
    await manager.async_run_now("future")
    assert plan.state is PlanState.FAILED
    assert len(plan.attempts) == 1
    assert "no longer exists" in (plan.attempts[0].error or "")
    assert issue_registry.async_get_issue(DOMAIN, "target_missing_future") is None


async def test_history_cleanup(
    hass: HomeAssistant, manager: FuopsManager, freezer: FrozenDateTimeFactory
) -> None:
    response = await hass.services.async_call(
        DOMAIN,
        "schedule",
        {
            "when": "om 5 minutter",
            "action": "input_boolean.turn_on",
            "entity_id": "input_boolean.heater",
            "language": "nb",
        },
        blocking=True,
        return_response=True,
    )
    await manager.async_run_now(response["plan_id"])
    freezer.tick(timedelta(days=31))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert response["plan_id"] not in manager.plans


async def test_store_from_a_newer_version(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    entry: MockConfigEntry,
    devices: None,
) -> None:
    hass_storage[STORAGE_KEY] = {
        "version": 2,
        "minor_version": 1,
        "key": STORAGE_KEY,
        "data": {"plans": []},
    }
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "newer version of FUOPS" in (entry.reason or "")


async def test_store_minor_migration(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    now = dt_util.utcnow()
    hass_storage[STORAGE_KEY] = {
        "version": 1,
        "minor_version": 0,
        "key": STORAGE_KEY,
        "data": {"plans": [stored_plan("a", "scheduled", now + timedelta(hours=1))]},
    }
    plans = await PlanStore(hass).async_load()
    assert list(plans) == ["a"]


async def test_remove_entry_deletes_the_store(
    hass: HomeAssistant,
    stored: dict[str, Any],
    hass_storage: dict[str, Any],
    entry: MockConfigEntry,
    manager: FuopsManager,
) -> None:
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert STORAGE_KEY not in hass_storage
