"""Regression tests for the v0.2.1 review fixes."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.fuops.const import (
    CALENDAR_MODE_MIRROR,
    CONF_BLOCKED_ACTIONS,
    CONF_CALENDAR_ENTITY,
    CONF_CALENDAR_MODE,
    DOMAIN,
)
from custom_components.fuops.manager import FuopsManager
from custom_components.fuops.models import PlanState


async def plan(hass: HomeAssistant, **extra: Any) -> str:
    response = await hass.services.async_call(
        DOMAIN,
        "schedule",
        {
            "when": "om 30 minutter",
            "action": "input_boolean.turn_on",
            "entity_id": "input_boolean.heater",
            "language": "nb",
            **extra,
        },
        blocking=True,
        return_response=True,
    )
    assert isinstance(response, dict)
    return str(response["plan_id"])


@pytest.mark.parametrize("key", ["area_id", "device_id", "floor_id", "label_id"])
async def test_target_keys_in_data_are_rejected(
    hass: HomeAssistant, manager: FuopsManager, key: str
) -> None:
    with pytest.raises(ServiceValidationError) as err:
        await plan(hass, data={key: "anything"})
    assert err.value.translation_key == "target_in_data"
    assert manager.plans == {}


async def test_entity_removed_and_added_back(
    hass: HomeAssistant,
    manager: FuopsManager,
    entity_registry: er.EntityRegistry,
    issue_registry: ir.IssueRegistry,
) -> None:
    plan_id = await plan(hass)
    old = entity_registry.async_get("input_boolean.heater")
    assert old is not None
    entity_registry.async_remove("input_boolean.heater")
    await hass.async_block_till_done()
    assert issue_registry.async_get_issue(DOMAIN, f"target_missing_{plan_id}")

    new = entity_registry.async_get_or_create(
        "input_boolean", "input_boolean", "heater-again", suggested_object_id="heater"
    )
    await hass.async_block_till_done()
    assert issue_registry.async_get_issue(DOMAIN, f"target_missing_{plan_id}") is None
    target = manager.plans[plan_id].targets[0]
    assert target.registry_id == new.id != old.id
    assert manager._missing_targets(manager.plans[plan_id]) == []


async def test_blocked_after_planning_is_not_run(
    hass: HomeAssistant, manager: FuopsManager, entry: MockConfigEntry
) -> None:
    plan_id = await plan(hass)
    manager.settings = type(manager.settings).from_options(
        {CONF_BLOCKED_ACTIONS: ["input_boolean.*"]}
    )
    await manager.async_run_now(plan_id)
    result = manager.plans[plan_id]
    assert result.state is PlanState.FAILED
    assert len(result.attempts) == 1
    assert hass.states.get("input_boolean.heater").state == "off"


async def test_unexpected_error_ends_the_plan(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    plan_id = await plan(hass)
    with patch.object(
        manager.validator, "check_schema", side_effect=TypeError("broken schema")
    ):
        await manager.async_run_now(plan_id)
    result = manager.plans[plan_id]
    assert result.state is PlanState.FAILED
    assert "broken schema" in (result.attempts[0].error or "")


async def test_cancel_needs_access(
    hass: HomeAssistant, manager: FuopsManager, hass_read_only_user: Any
) -> None:
    plan_id = await plan(hass)
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            "cancel",
            {"plan_id": plan_id},
            blocking=True,
            context=Context(user_id=hass_read_only_user.id),
        )
    assert err.value.translation_key == "plan_not_yours"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "run_now",
            {"plan_id": plan_id},
            blocking=True,
            context=Context(user_id=hass_read_only_user.id),
        )
    assert manager.plans[plan_id].state is PlanState.SCHEDULED


async def test_switching_the_mirrored_calendar_keeps_plans(
    hass: HomeAssistant,
    local_calendar: str,
    devices: None,
    notifications: dict[str, Any],
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CALENDAR_MODE: CALENDAR_MODE_MIRROR,
            CONF_CALENDAR_ENTITY: local_calendar,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    plan_id = await plan(hass, when="om 3 timer")
    manager: FuopsManager = entry.runtime_data.manager
    assert manager.plans[plan_id].calendar_entity_id == local_calendar

    second = MockConfigEntry(
        domain="local_calendar",
        data={"calendar_name": "Other", "storage_key": "other"},
    )
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    await hass.async_block_till_done()
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_CALENDAR_ENTITY: "calendar.other"}
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    manager = entry.runtime_data.manager
    moved = manager.plans[plan_id]
    assert moved.calendar_entity_id == "calendar.other"
    assert moved.calendar_event_uid

    # Checks of the new calendar never treat the old event as deleted.
    mirror = manager.calendar_sink
    assert mirror is not None
    for _ in range(3):
        await mirror._async_check()  # type: ignore[attr-defined]
    assert moved.state is PlanState.SCHEDULED


async def test_receiver_added_back_with_the_same_name(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    from homeassistant.config_entries import ConfigSubentry
    from pytest_homeassistant.common import async_mock_service

    calls = async_mock_service(hass, "notify", "mobile_app_x")
    entry = manager.entry
    hass.config_entries.async_add_subentry(
        entry,
        ConfigSubentry(
            data={"notify_action": "notify.mobile_app_x", "default": True},
            subentry_type="receiver",
            title="Kari",
            unique_id=None,
        ),
    )
    response = await hass.services.async_call(
        DOMAIN,
        "remind",
        {"when": "om 30 minutter", "message": "Hei", "language": "nb"},
        blocking=True,
        return_response=True,
    )
    old_id = next(iter(entry.subentries))
    hass.config_entries.async_remove_subentry(entry, old_id)
    hass.config_entries.async_add_subentry(
        entry,
        ConfigSubentry(
            data={"notify_action": "notify.mobile_app_x", "default": True},
            subentry_type="receiver",
            title="kari",
            unique_id=None,
        ),
    )
    await manager.async_run_now(str(response["plan_id"]))
    assert len(calls) == 1
