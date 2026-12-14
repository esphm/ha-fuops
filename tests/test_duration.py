""" "For N hours": the first step, then an undo step that puts things back."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.fuops.const import DOMAIN, STORAGE_KEY
from custom_components.fuops.manager import FuopsManager
from custom_components.fuops.models import PlanState
from tests.conftest import FakeDevice


async def schedule(hass: HomeAssistant, **data: Any) -> dict[str, Any]:
    response = await hass.services.async_call(
        DOMAIN,
        "schedule",
        {"language": "nb", **data},
        blocking=True,
        return_response=True,
    )
    assert isinstance(response, dict)
    return response


async def advance(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, delta: timedelta
) -> None:
    freezer.tick(delta)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_on_for_two_hours(
    hass: HomeAssistant, manager: FuopsManager, freezer: FrozenDateTimeFactory
) -> None:
    response = await schedule(
        hass,
        when="om 10 minutter",
        duration="to timer",
        action="input_boolean.turn_on",
        entity_id="input_boolean.heater",
    )
    [undo] = response["undo"]
    assert undo["summary"] == "Turn off: Varmepumpe"
    assert undo["undoes"] == response["plan_id"]
    assert response["other_plans_for_targets"] == []
    step = manager.plans[undo["plan_id"]]
    assert step.due_utc - manager.plans[response["plan_id"]].due_utc == timedelta(
        hours=2
    )

    await advance(hass, freezer, timedelta(minutes=10, seconds=1))
    assert hass.states.get("input_boolean.heater").state == "on"
    parent = manager.plans[response["plan_id"]]
    assert parent.state is PlanState.SUCCEEDED
    assert step.undo is not None
    assert step.undo.captured
    assert step.due_utc == parent.finished_at + timedelta(hours=2)

    await advance(hass, freezer, timedelta(hours=1, minutes=59))
    assert hass.states.get("input_boolean.heater").state == "on"
    await advance(hass, freezer, timedelta(minutes=2))
    assert hass.states.get("input_boolean.heater").state == "off"
    assert step.state is PlanState.SUCCEEDED


async def test_already_on_is_left_on(
    hass: HomeAssistant, manager: FuopsManager, freezer: FrozenDateTimeFactory
) -> None:
    await hass.services.async_call(
        "input_boolean", "turn_on", {"entity_id": "input_boolean.heater"}, blocking=True
    )
    response = await schedule(
        hass,
        when="om 10 minutter",
        duration="1 time",
        action="input_boolean.turn_on",
        entity_id="input_boolean.heater",
    )
    await advance(hass, freezer, timedelta(minutes=11))
    step = manager.plans[response["undo"][0]["plan_id"]]
    assert step.state is PlanState.CANCELLED
    assert "already like that" in (step.reason or "")
    await advance(hass, freezer, timedelta(hours=2))
    assert hass.states.get("input_boolean.heater").state == "on"


async def test_start_now(
    hass: HomeAssistant, manager: FuopsManager, freezer: FrozenDateTimeFactory
) -> None:
    response = await schedule(
        hass,
        duration={"minutes": 30},
        action="input_boolean.turn_on",
        entity_id="input_boolean.heater",
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("input_boolean.heater").state == "on"
    assert manager.plans[response["plan_id"]].state is PlanState.SUCCEEDED
    await advance(hass, freezer, timedelta(minutes=31))
    assert hass.states.get("input_boolean.heater").state == "off"


async def test_option_is_put_back(
    hass: HomeAssistant, manager: FuopsManager, freezer: FrozenDateTimeFactory
) -> None:
    response = await schedule(
        hass,
        when="om 5 minutter",
        duration="01:00:00",
        action="input_select.select_option",
        entity_id="input_select.house_mode",
        data={"option": "Guest"},
    )
    assert response["undo"][0]["summary"] == "Put back: House mode"
    await advance(hass, freezer, timedelta(minutes=6))
    assert hass.states.get("input_select.house_mode").state == "Guest"
    step = manager.plans[response["undo"][0]["plan_id"]]
    assert step.data == {"option": "Home"}
    assert step.summary == "Put back: House mode (option=Home)"
    await advance(hass, freezer, timedelta(hours=1))
    assert hass.states.get("input_select.house_mode").state == "Home"
    assert step.state is PlanState.SUCCEEDED


async def test_same_option_is_left(
    hass: HomeAssistant, manager: FuopsManager, freezer: FrozenDateTimeFactory
) -> None:
    response = await schedule(
        hass,
        when="om 5 minutter",
        duration="1 time",
        action="input_select.select_option",
        entity_id="input_select.house_mode",
        data={"option": "Home"},
    )
    await advance(hass, freezer, timedelta(minutes=6))
    step = manager.plans[response["undo"][0]["plan_id"]]
    assert step.state is PlanState.CANCELLED
    assert "nothing to put back" in (step.reason or "")


async def test_number_is_put_back(
    hass: HomeAssistant, manager: FuopsManager, freezer: FrozenDateTimeFactory
) -> None:
    response = await schedule(
        hass,
        when="om 5 minutter",
        duration="i 10 minutter",
        action="input_number.set_value",
        entity_id="input_number.level",
        data={"value": 5},
    )
    await advance(hass, freezer, timedelta(minutes=6))
    assert float(hass.states.get("input_number.level").state) == 5
    await advance(hass, freezer, timedelta(minutes=11))
    assert float(hass.states.get("input_number.level").state) == 0
    assert manager.plans[response["undo"][0]["plan_id"]].data == {"value": 0.0}


HEATER = {"action": "input_boolean.turn_on", "entity_id": "input_boolean.heater"}
SOON = {"when": "om 10 minutter"}


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (
            {**SOON, "action": "script.turn_on", "entity_id": "script.noop"}
            | {"duration": "1 time"},
            "no_undo",
        ),
        (
            {**SOON, "action": "input_boolean.toggle"}
            | {"entity_id": "input_boolean.heater", "duration": "1 time"},
            "no_undo",
        ),
        ({**SOON, **HEATER, "duration": "lenge"}, "invalid_duration"),
        ({**SOON, **HEATER, "duration": "400 dager"}, "duration_out_of_range"),
        (HEATER, "when_required"),
    ],
)
async def test_rejected(
    hass: HomeAssistant, manager: FuopsManager, data: dict[str, Any], error: str
) -> None:
    with pytest.raises(ServiceValidationError) as err:
        await schedule(hass, **data)
    assert err.value.translation_key == error
    assert manager.plans == {}


async def test_cancelling_first_step_cancels_undo(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    response = await schedule(
        hass,
        when="om 10 minutter",
        duration="1 time",
        action="input_boolean.turn_on",
        entity_id="input_boolean.heater",
    )
    await hass.services.async_call(
        DOMAIN, "cancel", {"plan_id": response["plan_id"]}, blocking=True
    )
    step = manager.plans[response["undo"][0]["plan_id"]]
    assert step.state is PlanState.CANCELLED
    assert "did not run" in (step.reason or "")


async def test_undo_waits_for_a_retried_first_step(
    hass: HomeAssistant,
    manager: FuopsManager,
    fake: FakeDevice,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake.mode = "raise"
    response = await schedule(
        hass,
        when="om 1 minutt",
        duration="1 minutt",
        action="fake.turn_on",
        entity_id="fake.device",
    )
    parent = manager.plans[response["plan_id"]]
    step = manager.plans[response["undo"][0]["plan_id"]]
    await advance(hass, freezer, timedelta(minutes=1, seconds=1))
    assert parent.state is PlanState.RETRY_WAIT
    fake.mode = "work"
    # The undo step's own time comes first: it waits for the retry.
    await advance(hass, freezer, timedelta(seconds=59))
    assert step.state is PlanState.SCHEDULED
    assert hass.states.get("fake.device").state == "off"
    await advance(hass, freezer, timedelta(seconds=2))
    assert parent.state is PlanState.SUCCEEDED
    assert hass.states.get("fake.device").state == "on"
    await advance(hass, freezer, timedelta(minutes=1, seconds=1))
    assert step.state is PlanState.SUCCEEDED
    assert hass.states.get("fake.device").state == "off"


async def test_failed_first_step_cancels_undo(
    hass: HomeAssistant,
    manager: FuopsManager,
    fake: FakeDevice,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake.mode = "raise"
    response = await schedule(
        hass,
        when="om 1 minutt",
        duration="3 timer",
        action="fake.turn_on",
        entity_id="fake.device",
    )
    for minutes in (1, 1, 5, 15):
        await advance(hass, freezer, timedelta(minutes=minutes, seconds=1))
    assert manager.plans[response["plan_id"]].state is PlanState.FAILED
    step = manager.plans[response["undo"][0]["plan_id"]]
    assert step.state is PlanState.CANCELLED
    await advance(hass, freezer, timedelta(hours=4))
    assert fake.calls
    assert all("turn_off" not in str(call) for call in fake.calls)


def _stored(plan_id: str, state: str, due: Any, **extra: Any) -> dict[str, Any]:
    return {
        "plan_id": plan_id,
        "created_at": (dt_util.utcnow() - timedelta(hours=5)).isoformat(),
        "created_by_user_id": None,
        "context_id": None,
        "source": "service",
        "when_text": "om litt",
        "due_utc": due.isoformat(),
        "targets": [{"entity_id": "input_boolean.heater", "registry_id": None}],
        "data": {},
        "state": state,
        "kind": "action",
        **extra,
    }


@pytest.fixture
def stored(hass_storage: dict[str, Any]) -> None:
    now = dt_util.utcnow()
    undo = {"duration_s": 3600, "mode": "on_off", "captured": True}
    hass_storage[STORAGE_KEY] = {
        "version": 1,
        "minor_version": 3,
        "key": STORAGE_KEY,
        "data": {
            "plans": [
                _stored(
                    "first",
                    "succeeded",
                    now - timedelta(hours=4),
                    action="input_boolean.turn_on",
                    summary="Turn on: Varmepumpe",
                    finished_at=(now - timedelta(hours=4)).isoformat(),
                ),
                _stored(
                    "undo",
                    "scheduled",
                    now - timedelta(hours=3),
                    action="input_boolean.turn_off",
                    summary="Turn off: Varmepumpe",
                    expected={"states": ["off"]},
                    undo={"parent_id": "first", **undo},
                ),
                _stored(
                    "running",
                    "running",
                    now - timedelta(minutes=10),
                    action="input_boolean.turn_on",
                    summary="Turn on: Varmepumpe",
                ),
                _stored(
                    "kept",
                    "scheduled",
                    now + timedelta(minutes=50),
                    action="input_boolean.turn_off",
                    summary="Turn off: Varmepumpe",
                    undo={"parent_id": "running", **undo},
                ),
                _stored(
                    "dropped",
                    "scheduled",
                    now + timedelta(minutes=50),
                    action="input_boolean.turn_off",
                    summary="Turn off: Varmepumpe",
                    undo={"parent_id": "running", **undo, "captured": False},
                ),
            ]
        },
    }


async def test_undo_runs_late_after_a_restart(
    hass: HomeAssistant, stored: None, manager: FuopsManager
) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)
    assert manager.plans["undo"].state is PlanState.SUCCEEDED
    assert manager.plans["running"].state is PlanState.UNKNOWN
    assert manager.plans["kept"].state is PlanState.SCHEDULED
    assert manager.plans["dropped"].state is PlanState.CANCELLED


async def test_voice_for_a_while(hass: HomeAssistant, manager: FuopsManager) -> None:
    context = llm.LLMContext(
        platform="test",
        context=Context(),
        language="nb-NO",
        assistant="conversation",
        device_id=None,
        agent_id="conversation.test",
    )
    api = await llm.async_get_api(hass, llm.LLM_API_ASSIST, context)
    result = await api.async_call_tool(
        llm.ToolInput(
            tool_name="fuops__schedule",
            tool_args={
                "duration": "to timer",
                "action": "input_boolean.turn_on",
                "name": "Varmepumpe",
            },
        )
    )
    assert not result.error, result.data
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("input_boolean.heater").state == "on"
    [undo] = result.data["undo"]
    assert manager.plans[undo["plan_id"]].due_utc > dt_util.utcnow() + timedelta(
        hours=1, minutes=59
    )
