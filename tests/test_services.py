"""The FUOPS actions, end to end: schedule, run, check, retry, notify."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.fuops.const import DOMAIN
from custom_components.fuops.manager import FuopsManager
from custom_components.fuops.models import AttemptResult, PlanState

from .conftest import FakeDevice


async def schedule(
    hass: HomeAssistant,
    when: str,
    action: str,
    target: dict[str, Any],
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    response = await hass.services.async_call(
        DOMAIN,
        "schedule",
        {
            "when": when,
            "action": action,
            "data": data or {},
            "language": "nb",
            **target,
        },
        blocking=True,
        return_response=True,
    )
    assert isinstance(response, dict)
    return response


async def advance(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    delta: timedelta,
    *,
    wait: bool = True,
) -> None:
    """Move the clock. ``wait=False`` when a result check is still pending."""
    freezer.tick(delta)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=wait)


async def test_schedule_runs_and_notifies(
    hass: HomeAssistant,
    manager: FuopsManager,
    freezer: FrozenDateTimeFactory,
    notifications: dict[str, tuple[str, str]],
) -> None:
    response = await schedule(
        hass,
        "om 2 minutter",
        "input_boolean.turn_on",
        {"entity_id": "input_boolean.heater"},
    )
    plan_id = response["plan_id"]
    assert response["state"] == "scheduled"
    assert response["summary"] == "Turn on: Varmepumpe"
    assert response["entity_ids"] == ["input_boolean.heater"]
    assert response["warnings"] == []
    assert hass.states.get("sensor.fuops_active_plans").state == "1"
    assert f"fuops_{plan_id}" not in notifications

    await advance(hass, freezer, timedelta(minutes=2, seconds=1))

    plan = manager.plans[plan_id]
    assert plan.state is PlanState.SUCCEEDED
    assert plan.attempts[0].result is AttemptResult.SUCCEEDED
    assert hass.states.get("input_boolean.heater").state == "on"
    title, message = notifications[f"fuops_{plan_id}"]
    assert title == "Planned action done"
    assert "Turn on: Varmepumpe" in message
    assert "om 2 minutter" in message
    assert hass.states.get("sensor.fuops_active_plans").state == "0"


async def test_select_option_is_checked(
    hass: HomeAssistant, manager: FuopsManager, freezer: FrozenDateTimeFactory
) -> None:
    response = await schedule(
        hass,
        "om et kvarter",
        "input_select.select_option",
        {"entity_id": "input_select.house_mode"},
        {"option": "Guest"},
    )
    await advance(hass, freezer, timedelta(minutes=16))
    assert manager.plans[response["plan_id"]].state is PlanState.SUCCEEDED
    assert hass.states.get("input_select.house_mode").state == "Guest"


async def test_script_is_sent_only(
    hass: HomeAssistant, manager: FuopsManager, freezer: FrozenDateTimeFactory
) -> None:
    response = await schedule(
        hass, "om 1 minutt", "script.turn_on", {"entity_id": "script.noop"}
    )
    await advance(hass, freezer, timedelta(minutes=2))
    plan = manager.plans[response["plan_id"]]
    assert plan.state is PlanState.SUCCEEDED
    assert plan.attempts[0].result is AttemptResult.SENT


async def test_check_failed_retries_then_fails(
    hass: HomeAssistant,
    manager: FuopsManager,
    fake: FakeDevice,
    freezer: FrozenDateTimeFactory,
    notifications: dict[str, tuple[str, str]],
) -> None:
    fake.mode = "ignore"
    response = await schedule(
        hass, "om 1 minutt", "fake.turn_on", {"entity_id": "fake.device"}
    )
    plan_id = response["plan_id"]
    plan = manager.plans[plan_id]

    await advance(hass, freezer, timedelta(minutes=1, seconds=1), wait=False)
    await advance(hass, freezer, timedelta(seconds=31))  # result check times out
    assert plan.state is PlanState.RETRY_WAIT
    assert plan.attempts[-1].result is AttemptResult.CHECK_FAILED
    title, message = notifications[f"fuops_{plan_id}"]
    assert title == "Planned action failed – retrying"
    assert "attempt 1 of 4" in message
    assert "Next attempt at" in message
    assert hass.states.get("sensor.fuops_next_plan").state != "unknown"

    for wait in (1, 5, 15):
        await advance(hass, freezer, timedelta(minutes=wait, seconds=1), wait=False)
        await advance(hass, freezer, timedelta(seconds=31))
    assert plan.state is PlanState.FAILED
    assert len(plan.attempts) == 4
    title, message = notifications[f"fuops_{plan_id}"]
    assert title == "Planned action failed"
    assert "not confirmed: fake.device is off" in message


async def test_error_retries_and_then_succeeds(
    hass: HomeAssistant,
    manager: FuopsManager,
    fake: FakeDevice,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake.mode = "raise"
    response = await schedule(
        hass, "om 1 minutt", "fake.turn_on", {"entity_id": "fake.device"}
    )
    plan = manager.plans[response["plan_id"]]
    await advance(hass, freezer, timedelta(minutes=1, seconds=1))
    assert plan.state is PlanState.RETRY_WAIT
    assert plan.attempts[0].error == "Device did not answer"

    fake.mode = "work"
    await advance(hass, freezer, timedelta(minutes=1, seconds=1))
    assert plan.state is PlanState.SUCCEEDED
    assert len(plan.attempts) == 2


async def test_unavailable_target_is_accepted_with_a_warning(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    hass.states.async_set("fake.device", "unavailable")
    response = await schedule(
        hass, "om 5 minutter", "fake.turn_on", {"entity_id": "fake.device"}
    )
    assert "unavailable" in response["warnings"][0]


async def test_target_by_area_is_expanded(
    hass: HomeAssistant, manager: FuopsManager, area_registry: Any, entity_registry: Any
) -> None:
    area = area_registry.async_create("Stue")
    entity_registry.async_update_entity("input_boolean.heater", area_id=area.id)
    response = await schedule(
        hass, "om 5 minutter", "input_boolean.turn_on", {"area_id": area.id}
    )
    assert response["entity_ids"] == ["input_boolean.heater"]


async def test_other_plans_for_the_same_target_are_listed(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    first = await schedule(
        hass,
        "om 5 minutter",
        "input_boolean.turn_on",
        {"entity_id": "input_boolean.heater"},
    )
    second = await schedule(
        hass,
        "om 9 minutter",
        "input_boolean.turn_off",
        {"entity_id": "input_boolean.heater"},
    )
    assert second["other_plans_for_targets"][0]["plan_id"] == first["plan_id"]


@pytest.mark.parametrize(
    ("when", "action", "target", "data", "key"),
    [
        (
            "om 5 minutter",
            "lock.unlock",
            {"entity_id": "fake.device"},
            {},
            "action_blocked",
        ),
        (
            "om 5 minutter",
            "homeassistant.turn_on",
            {"entity_id": "fake.device"},
            {},
            "action_blocked",
        ),
        (
            "om 5 minutter",
            "fake.nothing",
            {"entity_id": "fake.device"},
            {},
            "action_not_found",
        ),
        (
            "om 5 minutter",
            "fake.lookup",
            {"entity_id": "fake.device"},
            {},
            "action_returns_data",
        ),
        (
            "om 5 minutter",
            "fake.untargeted",
            {"entity_id": "fake.device"},
            {},
            "action_without_target",
        ),
        (
            "om 5 minutter",
            "not an action",
            {"entity_id": "fake.device"},
            {},
            "invalid_action",
        ),
        (
            "om 5 minutter",
            "input_boolean.turn_on",
            {"entity_id": "input_select.house_mode"},
            {},
            "action_not_supported",
        ),
        (
            "om 5 minutter",
            "input_boolean.turn_on",
            {"entity_id": "input_boolean.missing"},
            {},
            "entity_not_found",
        ),
        (
            "om 5 minutter",
            "input_select.select_option",
            {"entity_id": "input_select.house_mode"},
            {"option": "Ferie"},
            "invalid_option",
        ),
        (
            "om 5 minutter",
            "input_number.set_value",
            {"entity_id": "input_number.level"},
            {"value": 11},
            "out_of_range",
        ),
        (
            "om 5 minutter",
            "input_number.set_value",
            {"entity_id": "input_number.level"},
            {"value": 1.2},
            "out_of_range",
        ),
        (
            "om 5 minutter",
            "input_number.set_value",
            {"entity_id": "input_number.level"},
            {"value": "lots"},
            "invalid_data",
        ),
        (
            "om 5 minutter",
            "input_boolean.turn_on",
            {"entity_id": "input_boolean.heater"},
            {"entity_id": "input_boolean.heater"},
            "target_in_data",
        ),
        ("om 5 minutter", "input_boolean.turn_on", {}, {}, "no_target"),
        (
            "om 5 minutter",
            "input_boolean.turn_on",
            {"entity_id": "all"},
            {},
            "no_target",
        ),
        (
            "snart",
            "input_boolean.turn_on",
            {"entity_id": "input_boolean.heater"},
            {},
            "time_unknown_words",
        ),
        (
            "torsdag 24. desember 2027 kl 16",
            "input_boolean.turn_on",
            {"entity_id": "input_boolean.heater"},
            {},
            "time_weekday_mismatch",
        ),
        (
            "om 10 sekunder",
            "input_boolean.turn_on",
            {"entity_id": "input_boolean.heater"},
            {},
            "too_soon",
        ),
    ],
)
async def test_invalid_requests_are_rejected_and_not_saved(
    hass: HomeAssistant,
    manager: FuopsManager,
    when: str,
    action: str,
    target: dict[str, Any],
    data: dict[str, Any],
    key: str,
) -> None:
    with pytest.raises(ServiceValidationError) as err:
        await schedule(hass, when, action, target, data)
    assert err.value.translation_key == key
    assert err.value.translation_domain == DOMAIN
    assert str(err.value)  # translated message
    assert manager.plans == {}


async def test_duplicate_is_rejected(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    target = {"entity_id": "input_boolean.heater"}
    await schedule(hass, "om 5 minutter", "input_boolean.turn_on", target)
    with pytest.raises(ServiceValidationError) as err:
        await schedule(hass, "om 5 minutter", "input_boolean.turn_on", target)
    assert err.value.translation_key == "duplicate"
    assert len(manager.plans) == 1


async def test_permissions_follow_the_calling_user(
    hass: HomeAssistant, manager: FuopsManager, hass_read_only_user: Any
) -> None:
    from homeassistant.core import Context

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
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
            context=Context(user_id=hass_read_only_user.id),
        )
    assert err.value.translation_key == "not_allowed"


async def test_list_cancel_and_run_now(
    hass: HomeAssistant,
    manager: FuopsManager,
    notifications: dict[str, tuple[str, str]],
) -> None:
    first = await schedule(
        hass,
        "om 5 minutter",
        "input_boolean.turn_on",
        {"entity_id": "input_boolean.heater"},
    )
    second = await schedule(
        hass,
        "om 7 minutter",
        "input_boolean.turn_on",
        {"entity_id": "input_boolean.guest_light"},
    )
    listed = await hass.services.async_call(
        DOMAIN, "list", {}, blocking=True, return_response=True
    )
    assert [plan["plan_id"] for plan in listed["plans"]] == [
        first["plan_id"],
        second["plan_id"],
    ]
    only = await hass.services.async_call(
        DOMAIN,
        "list",
        {"entity_id": "input_boolean.guest_light"},
        blocking=True,
        return_response=True,
    )
    assert [plan["plan_id"] for plan in only["plans"]] == [second["plan_id"]]

    cancelled = await hass.services.async_call(
        DOMAIN,
        "cancel",
        {"plan_id": first["plan_id"]},
        blocking=True,
        return_response=True,
    )
    assert cancelled["cancelled"][0]["state"] == "cancelled"
    assert f"fuops_{first['plan_id']}" not in notifications

    ran = await hass.services.async_call(
        DOMAIN,
        "run_now",
        {"plan_id": second["plan_id"]},
        blocking=True,
        return_response=True,
    )
    assert ran["state"] == "succeeded"

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN, "cancel", {"plan_id": second["plan_id"]}, blocking=True
        )
    assert err.value.translation_key == "plan_not_active"
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN, "run_now", {"plan_id": "nope"}, blocking=True
        )
    assert err.value.translation_key == "plan_not_found"
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "cancel", {}, blocking=True)
    assert err.value.translation_key == "cancel_what"


async def test_cancel_by_entity(hass: HomeAssistant, manager: FuopsManager) -> None:
    for when in ("om 5 minutter", "om 6 minutter"):
        await schedule(
            hass, when, "input_boolean.turn_on", {"entity_id": "input_boolean.heater"}
        )
    result = await hass.services.async_call(
        DOMAIN,
        "cancel",
        {"entity_id": "input_boolean.heater"},
        blocking=True,
        return_response=True,
    )
    assert len(result["cancelled"]) == 2
    assert manager.active_plans() == []


async def test_parse_time(hass: HomeAssistant, manager: FuopsManager) -> None:
    result = await hass.services.async_call(
        DOMAIN,
        "parse_time",
        {"when": "i morgen klokka halv fire", "language": "nb"},
        blocking=True,
        return_response=True,
    )
    due = dt_util.parse_datetime(result["due"])
    assert due is not None
    assert (due.hour, due.minute) == (15, 30)
    assert result["assumptions"] == ["daytime_rule"]
    assert result["kind"] == "absolute"

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            "parse_time",
            {"when": "tomorrow at 4"},
            blocking=True,
            return_response=True,
        )
    assert err.value.translation_key == "time_unsupported_language"


async def test_actions_without_a_loaded_entry(hass: HomeAssistant) -> None:
    assert await __import__("homeassistant.setup").setup.async_setup_component(
        hass, DOMAIN, {}
    )
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN, "list", {}, blocking=True, return_response=True
        )
    assert err.value.translation_key == "not_loaded"
