"""Scheduler edge cases: late results, timeouts, unload while running."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import entity_registry as er, service
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.fuops.const import DOMAIN
from custom_components.fuops.manager import FuopsManager
from custom_components.fuops.models import PlanState
from custom_components.fuops.validator import FuopsValidationError

from .conftest import FakeDevice


async def plan(hass: HomeAssistant, action: str, entity_id: str, **data: Any) -> str:
    response = await hass.services.async_call(
        DOMAIN,
        "schedule",
        {
            "when": "om 30 minutter",
            "action": action,
            "entity_id": entity_id,
            "data": data,
            "language": "nb",
        },
        blocking=True,
        return_response=True,
    )
    assert isinstance(response, dict)
    return str(response["plan_id"])


async def test_late_state_change_counts(
    hass: HomeAssistant, manager: FuopsManager, fake: FakeDevice
) -> None:
    fake.mode = "ignore"
    plan_id = await plan(hass, "fake.turn_on", "fake.device")
    task = hass.async_create_task(manager.async_run_now(plan_id))
    for _ in range(20):
        await asyncio.sleep(0)
    assert manager.plans[plan_id].state is PlanState.RUNNING
    hass.states.async_set("fake.device", "on")
    await task
    assert manager.plans[plan_id].state is PlanState.SUCCEEDED


async def test_unload_while_running_leaves_running(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    manager: FuopsManager,
    hass_storage: dict[str, Any],
) -> None:
    release = asyncio.Event()

    async def slow(call: ServiceCall) -> None:
        await release.wait()

    hass.services.async_register("fake", "slow", slow)
    service.async_set_service_schema(
        hass, "fake", "slow", {"fields": {}, "target": {"entity": {}}}
    )
    plan_id = await plan(hass, "fake.slow", "fake.device")
    manager._start_run(plan_id)
    await asyncio.sleep(0)
    await hass.async_block_till_done()
    assert manager.plans[plan_id].state is PlanState.RUNNING
    await hass.config_entries.async_unload(entry.entry_id)
    saved = hass_storage["fuops.plans"]["data"]["plans"]
    assert saved[0]["state"] == "running"


async def test_action_timeout_is_retried(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    async def slow(call: ServiceCall) -> None:
        await asyncio.sleep(5)

    hass.services.async_register("fake", "slow", slow)
    service.async_set_service_schema(
        hass, "fake", "slow", {"fields": {}, "target": {"entity": {}}}
    )
    plan_id = await plan(hass, "fake.slow", "fake.device")
    with patch("custom_components.fuops.manager.ACTION_TIMEOUT", 0.01):
        await manager.async_run_now(plan_id)
    result = manager.plans[plan_id]
    assert result.state is PlanState.RETRY_WAIT
    assert result.attempts[0].error == "The action did not finish in time"


async def test_invalid_data_at_run_time_fails_without_retry(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    plan_id = await plan(hass, "input_number.set_value", "input_number.level", value=3)
    manager.plans[plan_id].data = {"value": "lots"}
    await manager.async_run_now(plan_id)
    assert manager.plans[plan_id].state is PlanState.FAILED
    assert len(manager.plans[plan_id].attempts) == 1


async def test_removed_registry_entry_fails(
    hass: HomeAssistant, manager: FuopsManager, entity_registry: er.EntityRegistry
) -> None:
    plan_id = await plan(hass, "input_boolean.turn_on", "input_boolean.heater")
    entity_registry.async_remove("input_boolean.heater")
    await hass.async_block_till_done()
    await manager.async_run_now(plan_id)
    assert manager.plans[plan_id].state is PlanState.FAILED


async def test_unrelated_rename_is_ignored(
    hass: HomeAssistant, manager: FuopsManager, entity_registry: er.EntityRegistry
) -> None:
    plan_id = await plan(hass, "input_boolean.turn_on", "input_boolean.heater")
    entity_registry.async_update_entity(
        "input_boolean.guest_light", new_entity_id="input_boolean.guest"
    )
    await hass.async_block_till_done()
    assert manager.plans[plan_id].entity_ids == ["input_boolean.heater"]


async def test_calendar_errors_never_break_a_run(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    plan_id = await plan(hass, "input_boolean.turn_on", "input_boolean.heater")
    manager.plans[plan_id].calendar_event_uid = "uid"
    sink = AsyncMock()
    sink.async_update.side_effect = RuntimeError("calendar down")
    manager.calendar_sink = sink
    await manager.async_run_now(plan_id)
    assert manager.plans[plan_id].state is PlanState.SUCCEEDED


async def test_inactive_plans_cannot_be_run_deleted_or_rerun(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    plan_id = await plan(hass, "input_boolean.turn_on", "input_boolean.heater")
    with pytest.raises(FuopsValidationError) as err:
        await manager.async_delete(plan_id)
    assert err.value.code == "plan_not_active"
    await manager.async_cancel(plan_id, "test")
    with pytest.raises(FuopsValidationError):
        await manager.async_run_now(plan_id)
    await manager._async_run(plan_id)
    assert manager.plans[plan_id].state is PlanState.CANCELLED
