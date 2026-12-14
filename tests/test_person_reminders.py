"""Person reminders: sent when a person arrives at or leaves a zone."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.fuops.const import DOMAIN, STORAGE_KEY
from custom_components.fuops.manager import FuopsManager
from custom_components.fuops.models import PlanState


@pytest.fixture(autouse=True)
def phone(hass: HomeAssistant) -> list[ServiceCall]:
    return async_mock_service(hass, "notify", "mobile_app_phone")


@pytest.fixture(autouse=True)
def kari_script(hass: HomeAssistant) -> list[ServiceCall]:
    return async_mock_service(hass, "script", "remind_kari")


def receiver(title: str, *, default: bool = False, **data: Any) -> ConfigSubentryData:
    return ConfigSubentryData(
        data={"default": default, "users": [], "devices": [], **data},
        subentry_type="receiver",
        title=title,
        unique_id=None,
    )


@pytest.fixture
def entry(hass_admin_user: Any) -> MockConfigEntry:
    """FUOPS with Ola (default, the admin user) and Kari."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={"calendar_mode": "own", "calendar_name": "Planned actions"},
        subentries_data=[
            receiver(
                "Ola",
                default=True,
                notify_action="notify.mobile_app_phone",
                users=[hass_admin_user.id],
            ),
            receiver("Kari", script="script.remind_kari"),
        ],
    )


@pytest.fixture(autouse=True)
def people(hass: HomeAssistant, hass_admin_user: Any) -> None:
    hass.states.async_set("zone.home", "0", {"friendly_name": "Home"})
    hass.states.async_set("zone.work", "0", {"friendly_name": "Jobb"})
    hass.states.async_set(
        "person.ola",
        "not_home",
        {"friendly_name": "Ola Nordmann", "user_id": hass_admin_user.id},
    )
    hass.states.async_set("person.kari", "home", {"friendly_name": "Kari"})


async def remind(
    hass: HomeAssistant, context: Context | None = None, **data: Any
) -> dict[str, Any]:
    response = await hass.services.async_call(
        DOMAIN,
        "remind",
        {"language": "nb", **data},
        blocking=True,
        return_response=True,
        context=context,
    )
    assert isinstance(response, dict)
    return response


async def move(hass: HomeAssistant, person: str, state: str) -> None:
    attributes = hass.states.get(person).attributes
    hass.states.async_set(person, state, attributes)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_when_i_get_home(
    hass: HomeAssistant,
    manager: FuopsManager,
    phone: list[ServiceCall],
    hass_admin_user: Any,
) -> None:
    response = await remind(
        hass,
        Context(user_id=hass_admin_user.id),
        message="Ta inn pakken",
        person="meg",
        event="arrive",
    )
    assert response["due"] is None
    assert response["due_text"] == "when Ola Nordmann arrives at Home"
    assert response["receiver"] == "Ola"
    assert response["trigger"]["person"] == "person.ola"
    assert response["warnings"] == []
    assert hass.states.get("sensor.fuops_next_plan").state == "unknown"
    assert hass.states.get("sensor.fuops_active_plans").state == "1"
    events = await calendar_events(hass)
    assert events == []

    await move(hass, "person.ola", "Jobb")
    assert phone == []
    await move(hass, "person.ola", "home")
    assert len(phone) == 1
    assert phone[0].data["message"] == "Ta inn pakken"
    plan = manager.plans[response["plan_id"]]
    assert plan.state is PlanState.SUCCEEDED
    assert plan.trigger is not None
    assert plan.trigger.fired_at is not None
    assert len(await calendar_events(hass)) == 1


async def calendar_events(hass: HomeAssistant) -> list[dict[str, Any]]:
    now = dt_util.now()
    result = await hass.services.async_call(
        "calendar",
        "get_events",
        {
            "entity_id": "calendar.fuops_planned_actions",
            "start_date_time": (now - timedelta(days=1)).isoformat(),
            "end_date_time": (now + timedelta(days=1)).isoformat(),
        },
        blocking=True,
        return_response=True,
    )
    assert isinstance(result, dict)
    events: list[dict[str, Any]] = result["calendar.fuops_planned_actions"]["events"]
    return events


async def test_when_kari_leaves_work(
    hass: HomeAssistant,
    manager: FuopsManager,
    kari_script: list[ServiceCall],
) -> None:
    await move(hass, "person.kari", "Jobb")
    response = await remind(
        hass,
        message="Kjøp melk",
        person="Kari",
        event="leave",
        zone="jobb",
        receiver="Kari",
    )
    assert response["due_text"] == "when Kari leaves Jobb"
    await move(hass, "person.kari", "unavailable")
    await move(hass, "person.kari", "Jobb")
    assert kari_script == []
    await move(hass, "person.kari", "not_home")
    assert len(kari_script) == 1


async def test_already_there_warns(hass: HomeAssistant, manager: FuopsManager) -> None:
    response = await remind(hass, message="Vanne blomstene", person="Kari")
    assert "next time they arrive" in response["warnings"][0]
    response = await remind(
        hass, message="Lås bilen", person="ola", event="leave", receiver="Kari"
    )
    assert "next time they leave" in response["warnings"][0]


async def test_unknown_states_do_not_fire(
    hass: HomeAssistant, manager: FuopsManager, phone: list[ServiceCall]
) -> None:
    await remind(hass, message="Hei", person="person.ola", event="arrive")
    await move(hass, "person.ola", "unknown")
    await move(hass, "person.ola", "not_home")
    assert phone == []
    await move(hass, "person.ola", "home")
    assert len(phone) == 1


async def test_until_today(
    hass: HomeAssistant,
    manager: FuopsManager,
    phone: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
    notifications: dict[str, tuple[str, str]],
) -> None:
    freezer.move_to("2026-12-14T15:00:00+01:00")
    response = await remind(
        hass, message="Hent pakken", person="Ola", until="i dag", event="arrive"
    )
    assert (
        response["due_text"]
        == "when Ola Nordmann arrives at Home, until Mon 14 Dec 23:59"
    )
    assert response["trigger"]["expires"].startswith("2026-12-14T23:59:59")
    freezer.move_to("2026-12-15T00:00:30+01:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    plan = manager.plans[response["plan_id"]]
    assert plan.state is PlanState.CANCELLED
    assert "not triggered before" in (plan.reason or "")
    assert notifications[f"fuops_{plan.plan_id}"][0] == "Reminder cancelled"
    await move(hass, "person.ola", "home")
    assert phone == []


async def test_run_now_and_cancel(
    hass: HomeAssistant, manager: FuopsManager, phone: list[ServiceCall]
) -> None:
    first = await remind(hass, message="En", person="Ola")
    second = await remind(hass, message="To", person="Ola")
    await hass.services.async_call(
        DOMAIN, "run_now", {"plan_id": first["plan_id"]}, blocking=True
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(phone) == 1
    await hass.services.async_call(
        DOMAIN, "cancel", {"plan_id": second["plan_id"]}, blocking=True
    )
    await move(hass, "person.ola", "home")
    assert len(phone) == 1
    assert manager._tracked == set()


@pytest.mark.parametrize(
    ("data", "error"),
    [
        ({"person": "Per"}, "person_not_found"),
        ({"person": "Ola", "when": "om 5 minutter"}, "time_and_person"),
        ({"person": "Ola", "zone": "Hytta"}, "zone_not_found"),
        ({"zone": "home"}, "person_needed"),
        ({}, "when_required"),
        ({"person": "Ola", "until": "om 10 sekunder"}, "too_soon"),
        ({"person": "Ola", "until": "snart"}, "time_unknown_words"),
    ],
)
async def test_rejected(
    hass: HomeAssistant, manager: FuopsManager, data: dict[str, Any], error: str
) -> None:
    with pytest.raises(ServiceValidationError) as err:
        await remind(hass, message="Noe", receiver="Kari", **data)
    assert err.value.translation_key == error


async def test_duplicate(hass: HomeAssistant, manager: FuopsManager) -> None:
    await remind(hass, message="Noe", person="Ola")
    with pytest.raises(ServiceValidationError) as err:
        await remind(hass, message="Noe", person="Ola")
    assert err.value.translation_key == "duplicate"


@pytest.fixture
def stored(hass_storage: dict[str, Any], entry: MockConfigEntry) -> None:
    now = dt_util.utcnow()

    def plan(plan_id: str, last_state: str, **trigger: Any) -> dict[str, Any]:
        return {
            "plan_id": plan_id,
            "created_at": (now - timedelta(hours=5)).isoformat(),
            "created_by_user_id": None,
            "context_id": None,
            "source": "service",
            "when_text": "",
            "due_utc": "9000-01-01T00:00:00+00:00",
            "action": "",
            "targets": [],
            "data": {},
            "summary": plan_id,
            "state": "scheduled",
            "kind": "reminder",
            "message": plan_id,
            "title": plan_id,
            "receiver_id": None,
            "receiver_name": "Ola",
            "trigger": {
                "entity_id": "person.ola",
                "event": "arrive",
                "zone_entity_id": "zone.home",
                "zone_state": "home",
                "person_name": "Ola",
                "zone_name": "Home",
                "last_state": last_state,
                **trigger,
            },
        }

    hass_storage[STORAGE_KEY] = {
        "version": 1,
        "minor_version": 3,
        "key": STORAGE_KEY,
        "data": {
            "plans": [
                plan("came_home_while_stopped", "not_home"),
                plan("was_home", "home"),
                plan(
                    "expired",
                    "not_home",
                    has_expiry=True,
                    event="leave",
                ),
            ]
        },
    }
    hass_storage[STORAGE_KEY]["data"]["plans"][2]["due_utc"] = (
        now - timedelta(hours=1)
    ).isoformat()


@pytest.fixture
def ola_came_home(hass: HomeAssistant, people: None) -> None:
    hass.states.async_set("person.ola", "home", {"friendly_name": "Ola"})


async def test_restart_catches_up(
    hass: HomeAssistant,
    stored: None,
    ola_came_home: None,
    phone: list[ServiceCall],
    manager: FuopsManager,
) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)
    plans = manager.plans
    assert plans["came_home_while_stopped"].state is PlanState.SUCCEEDED
    assert plans["was_home"].state is PlanState.SCHEDULED
    assert plans["expired"].state is PlanState.CANCELLED
    assert [call.data["message"] for call in phone] == ["came_home_while_stopped"]


@pytest.fixture
def ola_removed(hass: HomeAssistant, people: None) -> None:
    hass.states.async_remove("person.ola")


async def test_removed_person_is_reported(
    hass: HomeAssistant,
    stored: None,
    ola_removed: None,
    manager: FuopsManager,
    notifications: dict[str, tuple[str, str]],
) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "target_missing_was_home")
    assert issue is not None
    assert issue.translation_key == "person_missing"
    title, message = notifications["fuops_was_home"]
    assert title == "Reminder needs attention"
    assert "when Ola arrives at Home" in message


async def test_cancel_by_entity_cancels_first_step_and_undo(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    await hass.services.async_call(
        DOMAIN,
        "schedule",
        {
            "when": "om 10 minutter",
            "duration": "1 time",
            "action": "input_boolean.turn_on",
            "entity_id": "input_boolean.heater",
            "language": "nb",
        },
        blocking=True,
    )
    result = await hass.services.async_call(
        DOMAIN,
        "cancel",
        {"entity_id": "input_boolean.heater"},
        blocking=True,
        return_response=True,
    )
    assert isinstance(result, dict)
    assert len(result["cancelled"]) == 1
    assert manager.active_plans() == []
