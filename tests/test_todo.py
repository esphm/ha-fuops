"""The reminders to-do list."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.fuops.const import DOMAIN
from custom_components.fuops.manager import FuopsManager
from custom_components.fuops.models import PlanState

TODO = "todo.fuops_reminders"


@pytest.fixture(autouse=True)
def calls(hass: HomeAssistant) -> dict[str, list[ServiceCall]]:
    return {
        "phone": async_mock_service(hass, "notify", "mobile_app_phone"),
        "kari": async_mock_service(hass, "script", "remind_kari"),
    }


def receiver(title: str, *, default: bool = False, **data: Any) -> ConfigSubentryData:
    return ConfigSubentryData(
        data={"default": default, "users": [], "devices": [], **data},
        subentry_type="receiver",
        title=title,
        unique_id=None,
    )


@pytest.fixture
def entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={"calendar_mode": "own", "calendar_name": "Planned actions"},
        subentries_data=[
            receiver("Ola", default=True, notify_action="notify.mobile_app_phone"),
            receiver("Kari", script="script.remind_kari"),
        ],
    )


async def items(hass: HomeAssistant) -> list[dict[str, Any]]:
    result = await hass.services.async_call(
        "todo",
        "get_items",
        {"entity_id": TODO, "status": ["needs_action", "completed"]},
        blocking=True,
        return_response=True,
    )
    assert isinstance(result, dict)
    found: list[dict[str, Any]] = result[TODO]["items"]
    return found


async def todo(
    hass: HomeAssistant, service: str, context: Context | None = None, **data: Any
) -> None:
    await hass.services.async_call(
        "todo", service, {"entity_id": TODO, **data}, blocking=True, context=context
    )


def later(**delta: float) -> str:
    return (dt_util.now() + timedelta(**delta)).replace(microsecond=0).isoformat()


async def test_add_item_plans_a_reminder(
    hass: HomeAssistant,
    manager: FuopsManager,
    calls: dict[str, list[ServiceCall]],
    freezer: FrozenDateTimeFactory,
) -> None:
    await todo(hass, "add_item", item="Ta ut søppel", due_datetime=later(hours=1))
    await todo(
        hass,
        "add_item",
        item="Kari: Hent pakken",
        description="På postkontoret",
        due_datetime=later(hours=2),
    )
    assert hass.states.get(TODO).state == "2"
    first, second = await items(hass)
    assert first["summary"] == "Ta ut søppel"
    assert first["status"] == "needs_action"
    assert "description" not in first
    assert second["summary"] == "Kari: Hent pakken"
    assert second["description"] == "På postkontoret"
    plan = manager.plans[second["uid"]]
    assert plan.receiver_name == "Kari"
    assert plan.title == "Hent pakken"
    assert plan.message == "På postkontoret"
    assert hass.states.get("sensor.fuops_active_plans").state == "2"

    freezer.tick(timedelta(hours=1, seconds=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls["phone"][0].data["message"] == "Ta ut søppel"
    first, second = await items(hass)
    assert first["summary"] == "Kari: Hent pakken"
    assert second["status"] == "completed"
    assert hass.states.get(TODO).state == "1"


async def test_add_item_needs_a_time(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    with pytest.raises(ServiceValidationError) as err:
        await todo(hass, "add_item", item="Uten tid")
    assert err.value.translation_key == "todo_needs_time"
    with pytest.raises(ServiceValidationError) as err:
        await todo(hass, "add_item", item="For sent", due_datetime=later(minutes=-5))
    assert err.value.translation_key == "too_soon"


async def test_edit_move_tick_and_delete(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    await todo(hass, "add_item", item="Ring legen", due_datetime=later(hours=1))
    [item] = await items(hass)
    uid = item["uid"]

    await todo(hass, "update_item", item=uid, due_datetime=later(hours=3))
    plan = manager.plans[uid]
    assert plan.due_utc - dt_util.utcnow() > timedelta(hours=2, minutes=59)
    assert plan.state is PlanState.SCHEDULED

    await todo(hass, "update_item", item=uid, rename="Kari: Ring tannlegen")
    assert (plan.title, plan.message, plan.receiver_name) == (
        "Ring tannlegen",
        "Ring tannlegen",
        "Kari",
    )

    await todo(hass, "update_item", item="Kari: Ring tannlegen", status="completed")
    assert plan.state is PlanState.CANCELLED
    assert plan.reason == "ticked off in the to-do list"
    assert await items(hass) == []

    await todo(hass, "add_item", item="Vann blomster", due_datetime=later(hours=1))
    [item] = await items(hass)
    await todo(hass, "remove_item", item=[item["uid"]])
    assert manager.plans[item["uid"]].state is PlanState.CANCELLED


async def test_finished_items(
    hass: HomeAssistant,
    manager: FuopsManager,
    freezer: FrozenDateTimeFactory,
) -> None:
    await todo(hass, "add_item", item="Sendt", due_datetime=later(minutes=5))
    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    [item] = await items(hass)
    assert item["status"] == "completed"
    with pytest.raises(ServiceValidationError) as err:
        await todo(hass, "update_item", item=item["uid"], status="needs_action")
    assert err.value.translation_key == "todo_finished"
    await todo(hass, "remove_item", item=[item["uid"]])
    assert item["uid"] not in manager.plans


async def test_person_reminder_item(hass: HomeAssistant, manager: FuopsManager) -> None:
    hass.states.async_set("person.ola", "not_home", {"friendly_name": "Ola"})
    response = await hass.services.async_call(
        DOMAIN,
        "remind",
        {"message": "Ta med pakken", "person": "Ola"},
        blocking=True,
        return_response=True,
    )
    assert isinstance(response, dict)
    [item] = await items(hass)
    assert "due" not in item
    assert item["description"] == "when Ola arrives at Home"
    await todo(hass, "update_item", item=item["uid"], rename="Ta med to pakker")
    plan = manager.plans[item["uid"]]
    assert plan.message == "Ta med to pakker"
    with pytest.raises(ServiceValidationError) as err:
        await todo(hass, "update_item", item=item["uid"], due_datetime=later(hours=1))
    assert err.value.translation_key == "cannot_move"


async def test_other_users_may_not_change(
    hass: HomeAssistant, manager: FuopsManager, hass_admin_user: Any
) -> None:
    await todo(
        hass,
        "add_item",
        Context(user_id=hass_admin_user.id),
        item="Mitt",
        due_datetime=later(hours=1),
    )
    [item] = await items(hass)
    user = await hass.auth.async_create_user("Gjest", group_ids=["system-users"])
    with pytest.raises(ServiceValidationError) as err:
        await todo(
            hass,
            "remove_item",
            Context(user_id=user.id),
            item=[item["uid"]],
        )
    assert err.value.translation_key == "plan_not_yours"


async def test_moving_moves_the_mirrored_event(
    hass: HomeAssistant,
    local_calendar: str,
    devices: None,
    notifications: dict[str, tuple[str, str]],
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"calendar_mode": "mirror", "calendar_entity": local_calendar},
        subentries_data=[
            receiver("Ola", default=True, notify_action="notify.mobile_app_phone")
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    manager: FuopsManager = entry.runtime_data.manager
    await todo(hass, "add_item", item="Flytt meg", due_datetime=later(hours=1))
    [item] = await items(hass)
    new_time = later(hours=5)
    await todo(hass, "update_item", item=item["uid"], due_datetime=new_time)
    plan = manager.plans[item["uid"]]
    result = await hass.services.async_call(
        "calendar",
        "get_events",
        {"entity_id": local_calendar, "duration": {"days": 1}},
        blocking=True,
        return_response=True,
    )
    assert isinstance(result, dict)
    [event] = result[local_calendar]["events"]
    assert event["start"] == new_time
    assert plan.calendar_event_uid is not None
