"""Reminders: receivers, delivery, restarts, voice and the receiver setup flow."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.fuops.const import DOMAIN, STORAGE_KEY
from custom_components.fuops.manager import FuopsManager
from custom_components.fuops.models import PlanKind, PlanState
from custom_components.fuops.store import PlanStore


@pytest.fixture
def calls(hass: HomeAssistant) -> dict[str, list[ServiceCall]]:
    """Mock the delivery actions and record their calls."""
    return {
        "phone": async_mock_service(hass, "notify", "mobile_app_phone"),
        "script": async_mock_service(hass, "script", "remind_kari"),
        "send_message": async_mock_service(hass, "notify", "send_message"),
    }


def receiver(title: str, *, default: bool = False, **data: Any) -> ConfigSubentryData:
    return ConfigSubentryData(
        data={"default": default, "users": [], "devices": [], **data},
        subentry_type="receiver",
        title=title,
        unique_id=None,
    )


@pytest.fixture
def entry(hass_admin_user: Any) -> MockConfigEntry:
    """FUOPS with three receivers: Ola (default), Kari (script), ntfy."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={"calendar_mode": "own", "calendar_name": "Planned actions"},
        subentries_data=[
            receiver(
                "Ola",
                default=True,
                notify_action="notify.mobile_app_phone",
                data={"channel": "Reminders"},
                users=[hass_admin_user.id],
            ),
            receiver(
                "Kari", script="script.remind_kari", devices=["kitchen-satellite"]
            ),
            receiver("ntfy", notify_entity="notify.ntfy_info"),
        ],
    )


@pytest.fixture(autouse=True)
def ntfy_entity(hass: HomeAssistant) -> None:
    hass.states.async_set("notify.ntfy_info", "unknown")


async def remind(hass: HomeAssistant, **data: Any) -> dict[str, Any]:
    response = await hass.services.async_call(
        DOMAIN,
        "remind",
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


async def test_default_receiver_gets_it_on_time(
    hass: HomeAssistant,
    calls: dict[str, list[ServiceCall]],
    manager: FuopsManager,
    freezer: FrozenDateTimeFactory,
    notifications: dict[str, tuple[str, str]],
) -> None:
    response = await remind(
        hass, when="om 15 minutter", message="Ta ut søppelet", title="Søppel"
    )
    assert response["kind"] == "reminder"
    assert response["receiver"] == "Ola"
    assert response["summary"] == "Søppel"
    assert hass.states.get("sensor.fuops_active_plans").state == "1"

    await advance(hass, freezer, timedelta(minutes=14))
    assert calls["phone"] == []
    await advance(hass, freezer, timedelta(minutes=1, seconds=1))
    assert len(calls["phone"]) == 1
    assert calls["phone"][0].data == {
        "title": "Søppel",
        "message": "Ta ut søppelet",
        "data": {"channel": "Reminders"},
    }
    plan = manager.plans[response["plan_id"]]
    assert plan.state is PlanState.SUCCEEDED
    assert f"fuops_{plan.plan_id}" not in notifications


async def test_named_receiver_and_self_words(
    hass: HomeAssistant, calls: dict[str, list[ServiceCall]], manager: FuopsManager
) -> None:
    kari = await remind(
        hass, when="om 5 minutter", message="Lad telefonen", receiver="kari"
    )
    assert kari["receiver"] == "Kari"
    me = await remind(hass, when="om 6 minutter", message="Ring", receiver="meg")
    assert me["receiver"] == "Ola"
    ntfy = await remind(hass, when="om 7 minutter", message="Post", receiver="NTFY")
    assert ntfy["receiver"] == "ntfy"

    await manager.async_run_now(kari["plan_id"])
    call = calls["script"][0].data
    assert call["title"] == "Lad telefonen"
    assert call["message"] == "Lad telefonen"
    assert call["plan_id"] == kari["plan_id"]
    assert call["due"]
    await manager.async_run_now(ntfy["plan_id"])
    assert calls["send_message"][0].data == {
        "entity_id": "notify.ntfy_info",
        "title": "Post",
        "message": "Post",
    }


async def test_receiver_by_user_and_by_device(
    hass: HomeAssistant,
    calls: dict[str, list[ServiceCall]],
    manager: FuopsManager,
    hass_admin_user: Any,
) -> None:
    by_user = await hass.services.async_call(
        DOMAIN,
        "remind",
        {"when": "om 5 minutter", "message": "Hei", "language": "nb"},
        blocking=True,
        return_response=True,
        context=Context(user_id=hass_admin_user.id),
    )
    assert by_user["receiver"] == "Ola"

    llm_context = llm.LLMContext(
        platform="test",
        context=Context(),
        language="nb-NO",
        assistant="conversation",
        device_id="kitchen-satellite",
        agent_id="conversation.test",
    )
    api = await llm.async_get_api(hass, llm.LLM_API_ASSIST, llm_context)
    result = await api.async_call_tool(
        llm.ToolInput(
            "fuops__remind",
            {"when": "i morgen klokka åtte", "message": "Ta med matpakke"},
        )
    )
    assert not result.error
    assert result.data["receiver"] == "Kari"
    assert result.data["due_text"].endswith("08:00")


@pytest.mark.parametrize(
    ("data", "key"),
    [
        ({"receiver": "Per"}, "receiver_not_found"),
        ({"message": "  "}, "empty_message"),
        ({"when": "snart"}, "time_unknown_words"),
    ],
)
async def test_rejected_reminders(
    hass: HomeAssistant,
    calls: dict[str, list[ServiceCall]],
    manager: FuopsManager,
    data: dict[str, Any],
    key: str,
) -> None:
    with pytest.raises(ServiceValidationError) as err:
        await remind(hass, **({"when": "om 5 minutter", "message": "Hei"} | data))
    assert err.value.translation_key == key
    assert manager.plans == {}


async def test_duplicate_reminder(
    hass: HomeAssistant, calls: dict[str, list[ServiceCall]], manager: FuopsManager
) -> None:
    await remind(hass, when="om 5 minutter", message="Hei")
    with pytest.raises(ServiceValidationError) as err:
        await remind(hass, when="om 5 minutter", message="Hei")
    assert err.value.translation_key == "duplicate"


async def test_unreachable_and_unavailable_receivers(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    # No mocked services: the script and the notify action do not exist.
    with pytest.raises(ServiceValidationError) as err:
        await remind(hass, when="om 5 minutter", message="Hei", receiver="Kari")
    assert err.value.translation_key == "receiver_unreachable"
    hass.states.async_set("notify.ntfy_info", "unavailable")
    response = await remind(hass, when="om 5 minutter", message="Hei", receiver="ntfy")
    assert "unavailable" in response["warnings"][0]


async def test_no_receivers_or_no_default(
    hass: HomeAssistant, devices: None, notifications: dict[str, Any]
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"calendar_mode": "own"},
        subentries_data=[receiver("Kari", script="script.remind_kari")],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    with pytest.raises(ServiceValidationError) as err:
        await remind(hass, when="om 5 minutter", message="Hei")
    assert err.value.translation_key == "no_default_receiver"
    assert err.value.translation_placeholders == {"names": "Kari"}

    for subentry_id in list(entry.subentries):
        hass.config_entries.async_remove_subentry(entry, subentry_id)
    with pytest.raises(ServiceValidationError) as err:
        await remind(hass, when="om 5 minutter", message="Hei")
    assert err.value.translation_key == "no_receivers"


async def test_failed_delivery_is_retried(
    hass: HomeAssistant,
    manager: FuopsManager,
    freezer: FrozenDateTimeFactory,
    notifications: dict[str, tuple[str, str]],
) -> None:
    sent: list[ServiceCall] = []

    async def flaky(call: ServiceCall) -> None:
        sent.append(call)
        if len(sent) == 1:
            raise HomeAssistantError("Phone not registered")

    hass.services.async_register("notify", "mobile_app_phone", flaky)
    response = await remind(hass, when="om 2 minutter", message="Hei")
    plan_id = response["plan_id"]
    await advance(hass, freezer, timedelta(minutes=2, seconds=1))
    title, message = notifications[f"fuops_{plan_id}"]
    assert title == "Reminder not sent – retrying"
    assert "Phone not registered" in message
    assert "for Ola" in message

    await advance(hass, freezer, timedelta(minutes=1, seconds=1))
    assert manager.plans[plan_id].state is PlanState.SUCCEEDED
    assert f"fuops_{plan_id}" not in notifications


def stored_reminder(
    plan_id: str, due: Any, receiver_id: str, receiver_name: str = "Ola"
) -> dict[str, Any]:
    return {
        "plan_id": plan_id,
        "created_at": (dt_util.utcnow() - timedelta(hours=1)).isoformat(),
        "created_by_user_id": None,
        "context_id": None,
        "source": "voice",
        "when_text": "om litt",
        "due_utc": due.isoformat(),
        "action": "",
        "targets": [],
        "data": {},
        "expected": None,
        "summary": "Søppel",
        "state": "scheduled",
        "kind": "reminder",
        "title": "Søppel",
        "message": "Ta ut søppelet",
        "receiver_id": receiver_id,
        "receiver_name": receiver_name,
    }


async def test_reminder_grace_after_restart(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    entry: MockConfigEntry,
    calls: dict[str, list[ServiceCall]],
    devices: None,
    notifications: dict[str, tuple[str, str]],
) -> None:
    ola = next(s.subentry_id for s in entry.subentries.values() if s.title == "Ola")
    now = dt_util.utcnow()
    hass_storage[STORAGE_KEY] = {
        "version": 1,
        "minor_version": 2,
        "key": STORAGE_KEY,
        "data": {
            "plans": [
                stored_reminder("late", now - timedelta(minutes=20), ola),
                stored_reminder("missed", now - timedelta(minutes=40), ola),
                stored_reminder("gone", now + timedelta(hours=1), "deleted", "Removed"),
            ]
        },
    }
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    manager: FuopsManager = entry.runtime_data.manager

    assert manager.plans["late"].state is PlanState.SUCCEEDED
    message = calls["phone"][0].data["message"]
    assert message.startswith("Ta ut søppelet (delayed: it was due at")
    assert manager.plans["missed"].state is PlanState.MISSED
    assert notifications["fuops_missed"][0] == "Reminder missed"
    assert notifications["fuops_gone"][0] == "Reminder needs attention"

    await manager.async_run_now("gone")
    assert manager.plans["gone"].state is PlanState.FAILED
    assert "no longer exists" in (manager.plans["gone"].attempts[0].error or "")


async def test_store_migration_adds_kind(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    plan = stored_reminder("old", dt_util.utcnow() + timedelta(hours=1), "x")
    for key in ("kind", "title", "message", "receiver_id", "receiver_name"):
        plan.pop(key)
    plan["action"] = "input_boolean.turn_on"
    hass_storage[STORAGE_KEY] = {
        "version": 1,
        "minor_version": 1,
        "key": STORAGE_KEY,
        "data": {"plans": [plan]},
    }
    plans = await PlanStore(hass).async_load()
    assert plans["old"].kind is PlanKind.ACTION


async def test_voice_list_and_cancel_by_text(
    hass: HomeAssistant, calls: dict[str, list[ServiceCall]], manager: FuopsManager
) -> None:
    await remind(hass, when="om 10 minutter", message="Ta ut søppelet")
    await remind(hass, when="om 20 minutter", message="Ring mamma")
    llm_context = llm.LLMContext(
        platform="test",
        context=Context(),
        language="nb",
        assistant="conversation",
        device_id=None,
        agent_id="conversation.test",
    )
    api = await llm.async_get_api(hass, llm.LLM_API_ASSIST, llm_context)
    listed = await api.async_call_tool(llm.ToolInput("fuops__list", {}))
    assert [plan["kind"] for plan in listed.data["plans"]] == ["reminder", "reminder"]

    result = await api.async_call_tool(
        llm.ToolInput("fuops__cancel", {"text": "søppel"})
    )
    assert not result.error
    assert result.data["cancelled"]["message"] == "Ta ut søppelet"
    assert len(manager.active_plans()) == 1


async def test_calendar_and_diagnostics(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    calls: dict[str, list[ServiceCall]],
    manager: FuopsManager,
    hass_client: ClientSessionGenerator,
) -> None:
    await remind(hass, when="om 10 minutter", message="Ta ut søppelet", title="Søppel")
    state = hass.states.get("calendar.fuops_planned_actions")
    assert state is not None
    assert state.attributes["message"] == "🔔 Søppel"
    assert "Receiver: Ola" in state.attributes["description"]

    result = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    plan = result["plans"][0]
    assert plan["message"] == "**REDACTED**"
    assert plan["summary"] == "**REDACTED**"
    assert {r["name"] for r in result["receivers"]} == {"Ola", "Kari", "ntfy"}


async def _receiver_flow(hass: HomeAssistant, entry_id: str) -> Any:
    return await hass.config_entries.subentries.async_init(
        (entry_id, "receiver"), context={"source": "user"}
    )


async def test_receiver_flow(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    calls: dict[str, list[ServiceCall]],
    manager: FuopsManager,
) -> None:
    result = await _receiver_flow(hass, entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    flow_id = result["flow_id"]
    configure = hass.config_entries.subentries.async_configure

    result = await configure(flow_id, {"name": "Per"})
    assert result["errors"] == {"base": "one_delivery"}
    result = await configure(
        flow_id, {"name": "ola", "notify_entity": "notify.ntfy_info", "default": True}
    )
    assert result["errors"] == {"name": "name_taken", "default": "default_taken"}
    result = await configure(flow_id, {"name": "Per", "notify_action": "notify.nope"})
    assert result["errors"] == {"notify_action": "notify_action_not_found"}
    result = await configure(
        flow_id,
        {"name": "Per", "script": "script.remind_kari", "data": {"x": 1}},
    )
    assert result["errors"] == {"data": "data_needs_notify_action"}
    result = await configure(flow_id, {"name": " Per ", "script": "script.remind_kari"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    per = next(s for s in entry.subentries.values() if s.title == "Per")
    assert per.data == {
        "script": "script.remind_kari",
        "users": [],
        "devices": [],
        "default": False,
    }

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "receiver"),
        context={"source": "reconfigure", "subentry_id": per.subentry_id},
    )
    result = await configure(
        result["flow_id"], {"name": "Per N", "notify_entity": "notify.ntfy_info"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    per = entry.subentries[per.subentry_id]
    assert per.title == "Per N"
    assert per.data["notify_entity"] == "notify.ntfy_info"
