"""The own calendar, and mirroring into an existing calendar."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.calendar.const import DATA_COMPONENT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.typing import WebSocketGenerator

from custom_components.fuops.const import (
    CALENDAR_MODE_MIRROR,
    CONF_CALENDAR_ENTITY,
    CONF_CALENDAR_MODE,
    DOMAIN,
)
from custom_components.fuops.manager import FuopsManager
from custom_components.fuops.models import PlanState

OWN = "calendar.fuops_planned_actions"


async def schedule(hass: HomeAssistant, when: str = "om 30 minutter") -> str:
    response = await hass.services.async_call(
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
    assert isinstance(response, dict)
    return str(response["plan_id"])


async def events(hass: HomeAssistant, entity_id: str) -> list[dict[str, Any]]:
    now = dt_util.now()
    result = await hass.services.async_call(
        "calendar",
        "get_events",
        {
            "entity_id": entity_id,
            "start_date_time": now - timedelta(days=1),
            "end_date_time": now + timedelta(days=2),
        },
        blocking=True,
        return_response=True,
    )
    assert isinstance(result, dict)
    found: list[dict[str, Any]] = result[entity_id]["events"]
    return found


async def test_own_calendar_shows_plans(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    plan_id = await schedule(hass)
    state = hass.states.get(OWN)
    assert state is not None
    assert state.attributes["message"] == "Turn on: Varmepumpe"
    found = await events(hass, OWN)
    assert len(found) == 1
    assert plan_id in found[0]["description"]
    assert 'Time as said: "om 30 minutter"' in found[0]["description"]

    await manager.async_run_now(plan_id)
    found = await events(hass, OWN)
    assert found[0]["summary"] == "✓ Turn on: Varmepumpe"


async def test_deleting_the_event_cancels_the_plan(
    hass: HomeAssistant,
    manager: FuopsManager,
    hass_ws_client: WebSocketGenerator,
    notifications: dict[str, tuple[str, str]],
) -> None:
    plan_id = await schedule(hass)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": "calendar/event/delete", "entity_id": OWN, "uid": plan_id}
    )
    assert (await client.receive_json())["success"]
    assert manager.plans[plan_id].state is PlanState.CANCELLED
    title, message = notifications[f"fuops_{plan_id}"]
    assert title == "Planned action cancelled"
    assert "the calendar event was deleted" in message
    assert await events(hass, OWN) == []

    # Deleting it again removes the cancelled plan from the history.
    await client.send_json_auto_id(
        {"type": "calendar/event/delete", "entity_id": OWN, "uid": plan_id}
    )
    assert (await client.receive_json())["success"]
    assert plan_id not in manager.plans
    await client.send_json_auto_id(
        {"type": "calendar/event/delete", "entity_id": OWN, "uid": plan_id}
    )
    assert not (await client.receive_json())["success"]


async def test_deleting_a_finished_event_removes_it(
    hass: HomeAssistant, manager: FuopsManager, hass_ws_client: WebSocketGenerator
) -> None:
    plan_id = await schedule(hass)
    await manager.async_run_now(plan_id)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": "calendar/event/delete", "entity_id": OWN, "uid": plan_id}
    )
    assert (await client.receive_json())["success"]
    assert plan_id not in manager.plans


async def test_custom_calendar_name(hass: HomeAssistant, devices: None) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_CALENDAR_MODE: "own", "calendar_name": "Planlagt"}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("calendar.fuops_planlagt") is not None


@pytest.fixture
def mirror_entry(local_calendar: str) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_CALENDAR_MODE: CALENDAR_MODE_MIRROR,
            CONF_CALENDAR_ENTITY: local_calendar,
        },
    )


@pytest.fixture
async def mirror(
    hass: HomeAssistant,
    local_calendar: str,
    mirror_entry: MockConfigEntry,
    devices: None,
    notifications: dict[str, tuple[str, str]],
) -> FuopsManager:
    mirror_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mirror_entry.entry_id)
    await hass.async_block_till_done()
    manager: FuopsManager = mirror_entry.runtime_data.manager
    return manager


async def test_mirror_creates_updates_and_removes(
    hass: HomeAssistant, local_calendar: str, mirror: FuopsManager
) -> None:
    assert hass.states.get(OWN) is None
    plan_id = await schedule(hass)
    plan = mirror.plans[plan_id]
    assert plan.calendar_event_uid
    found = await events(hass, local_calendar)
    assert found[0]["summary"] == "Turn on: Varmepumpe"

    await mirror.async_run_now(plan_id)
    found = await events(hass, local_calendar)
    assert found[0]["summary"] == "✓ Turn on: Varmepumpe"

    second = await schedule(hass, "om 40 minutter")
    await mirror.async_cancel(second, "test")
    assert len(await events(hass, local_calendar)) == 1


async def test_mirror_deleted_event_cancels_after_two_checks(
    hass: HomeAssistant,
    local_calendar: str,
    mirror: FuopsManager,
    freezer: FrozenDateTimeFactory,
    notifications: dict[str, tuple[str, str]],
) -> None:
    plan_id = await schedule(hass, "om 2 timer")
    uid = mirror.plans[plan_id].calendar_event_uid
    assert uid
    await hass.data[DATA_COMPONENT].get_entity(local_calendar).async_delete_event(uid)

    freezer.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert mirror.plans[plan_id].state is PlanState.SCHEDULED

    freezer.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert mirror.plans[plan_id].state is PlanState.CANCELLED
    assert notifications[f"fuops_{plan_id}"][0] == "Planned action cancelled"


async def test_mirror_never_cancels_when_the_calendar_cannot_be_read(
    hass: HomeAssistant,
    local_calendar: str,
    mirror: FuopsManager,
    freezer: FrozenDateTimeFactory,
) -> None:
    plan_id = await schedule(hass, "om 2 timer")
    calendar = hass.data[DATA_COMPONENT].get_entity(local_calendar)
    uid = mirror.plans[plan_id].calendar_event_uid
    assert uid
    await calendar.async_delete_event(uid)
    with patch.object(
        type(calendar), "async_get_events", side_effect=HomeAssistantError("offline")
    ):
        for _ in range(3):
            freezer.tick(timedelta(minutes=5, seconds=1))
            async_fire_time_changed(hass)
            await hass.async_block_till_done(wait_background_tasks=True)
    assert mirror.plans[plan_id].state is PlanState.SCHEDULED


async def test_mirror_moved_event_keeps_the_time(
    hass: HomeAssistant,
    local_calendar: str,
    mirror: FuopsManager,
    freezer: FrozenDateTimeFactory,
    notifications: dict[str, tuple[str, str]],
) -> None:
    plan_id = await schedule(hass, "om 2 timer")
    plan = mirror.plans[plan_id]
    assert plan.calendar_event_uid
    start = dt_util.as_local(plan.due_utc) + timedelta(hours=1)
    await (
        hass.data[DATA_COMPONENT]
        .get_entity(local_calendar)
        .async_update_event(
            plan.calendar_event_uid,
            {
                "dtstart": start,
                "dtend": start + timedelta(minutes=15),
                "summary": "moved",
            },
        )
    )
    freezer.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    due_before = plan.due_utc
    assert plan.state is PlanState.SCHEDULED
    assert plan.due_utc == due_before
    assert notifications[f"fuops_{plan_id}"][0] == "Planned action time not changed"


async def test_mirror_failure_does_not_block_scheduling(
    hass: HomeAssistant, local_calendar: str, mirror: FuopsManager
) -> None:
    await hass.config_entries.async_unload(
        hass.config_entries.async_entries("local_calendar")[0].entry_id
    )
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
    assert "could not be added to the calendar" in response["warnings"][0]
    assert mirror.plans[response["plan_id"]].state is PlanState.SCHEDULED
