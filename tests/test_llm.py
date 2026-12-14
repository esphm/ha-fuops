"""Voice tools on the Assist API."""

from __future__ import annotations

from typing import Any

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.fuops.const import DOMAIN
from custom_components.fuops.llm import ScheduleTool
from custom_components.fuops.manager import FuopsManager
from custom_components.fuops.models import PlanSource, PlanState


@pytest.fixture
def llm_context() -> llm.LLMContext:
    return llm.LLMContext(
        platform="test",
        context=Context(),
        language="nb-NO",
        assistant="conversation",
        device_id=None,
        agent_id="conversation.test",
    )


async def call(
    hass: HomeAssistant, llm_context: llm.LLMContext, tool: str, **args: Any
) -> llm.ToolResult:
    api = await llm.async_get_api(hass, llm.LLM_API_ASSIST, llm_context)
    return await api.async_call_tool(llm.ToolInput(tool_name=tool, tool_args=args))


async def test_tools_and_prompt_are_offered(
    hass: HomeAssistant, manager: FuopsManager, llm_context: llm.LLMContext
) -> None:
    api = await llm.async_get_api(hass, llm.LLM_API_ASSIST, llm_context)
    names = {tool.name for tool in api.tools}
    assert {"fuops__schedule", "fuops__list", "fuops__cancel"} <= names
    assert "always call fuops__schedule" in api.api_prompt
    assert "never use intent__schedule_command" in api.api_prompt
    tool = next(tool for tool in api.tools if tool.name == "fuops__schedule")
    assert tool.integration == DOMAIN
    assert "every request to do something later" in (tool.description or "")


async def test_not_offered_on_other_apis_or_when_unloaded(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    manager: FuopsManager,
    llm_context: llm.LLMContext,
) -> None:
    from custom_components.fuops.llm import async_get_tools

    assert async_get_tools(hass, llm_context, llm.LLM_API_HOME_ASSISTANT) is None
    await hass.config_entries.async_unload(entry.entry_id)
    assert async_get_tools(hass, llm_context, llm.LLM_API_ASSIST) is None
    result = await ScheduleTool().async_call(
        hass,
        llm.ToolInput("fuops__schedule", {"when": "om 5 minutter", "action": "x.y"}),
        llm_context,
    )
    assert result.error
    assert result.data["error"] == "not_loaded"


async def test_schedule_by_name(
    hass: HomeAssistant, manager: FuopsManager, llm_context: llm.LLMContext
) -> None:
    result = await call(
        hass,
        llm_context,
        "fuops__schedule",
        when="om 15 minutter",
        action="input_boolean.turn_on",
        name="Varmepumpe",
    )
    assert not result.error
    assert result.data["summary"] == "Turn on: Varmepumpe"
    assert result.data["due_text"]
    plan = manager.plans[str(result.data["plan_id"])]
    assert plan.source is PlanSource.VOICE
    assert plan.language == "nb-NO"


async def test_schedule_errors_are_tool_errors(
    hass: HomeAssistant, manager: FuopsManager, llm_context: llm.LLMContext
) -> None:
    hidden = await call(
        hass,
        llm_context,
        "fuops__schedule",
        when="om 15 minutter",
        action="input_boolean.turn_on",
        name="Skjult",
    )
    assert hidden.error
    assert hidden.data["error"] == "target_not_found"

    passed = await call(
        hass,
        llm_context,
        "fuops__schedule",
        when="i dag kl 00:01",
        action="input_boolean.turn_on",
        name="Varmepumpe",
    )
    assert passed.error
    assert passed.data["error"] in {"time_today_passed", "too_soon"}

    english = await call(
        hass,
        llm_context,
        "fuops__schedule",
        when="tomorrow at 4",
        action="input_boolean.turn_on",
        name="Varmepumpe",
    )
    assert english.data["error"] == "time_unknown_words"
    assert manager.plans == {}


async def test_list_and_cancel(
    hass: HomeAssistant, manager: FuopsManager, llm_context: llm.LLMContext
) -> None:
    for when in ("om 15 minutter", "om 30 minutter"):
        await call(
            hass,
            llm_context,
            "fuops__schedule",
            when=when,
            action="input_boolean.turn_on",
            name="Varmepumpe",
        )
    await call(
        hass,
        llm_context,
        "fuops__schedule",
        when="om 20 minutter",
        action="input_boolean.turn_on",
        name="Gjestelys",
    )
    # A plan on an entity that is not exposed is invisible to voice.
    hidden = await hass.services.async_call(
        DOMAIN,
        "schedule",
        {
            "when": "om 25 minutter",
            "action": "input_boolean.turn_on",
            "entity_id": "input_boolean.hidden",
            "language": "nb",
        },
        blocking=True,
        return_response=True,
    )

    listed = await call(hass, llm_context, "fuops__list")
    assert len(listed.data["plans"]) == 3
    only = await call(hass, llm_context, "fuops__list", name="Gjestelys")
    assert len(only.data["plans"]) == 1

    several = await call(hass, llm_context, "fuops__cancel", name="Varmepumpe")
    assert several.error
    assert several.data["error"] == "several_plans"
    assert len(several.data["candidates"]) == 2

    one = await call(
        hass, llm_context, "fuops__cancel", name="Varmepumpe", when="om 30 minutter"
    )
    assert not one.error
    assert one.data["cancelled"]["state"] == "cancelled"
    assert len(manager.active_plans()) == 3

    by_id = await call(
        hass,
        llm_context,
        "fuops__cancel",
        plan_id=str(only.data["plans"][0]["plan_id"]),
    )
    assert not by_id.error

    invisible = await call(
        hass, llm_context, "fuops__cancel", plan_id=str(hidden["plan_id"])
    )
    assert invisible.data["error"] == "no_matching_plan"
    unknown = await call(hass, llm_context, "fuops__cancel", plan_id="nope")
    assert unknown.data["error"] == "plan_not_found"
    assert manager.plans[str(hidden["plan_id"])].state is PlanState.SCHEDULED


async def test_utterance_is_kept(
    hass: HomeAssistant, manager: FuopsManager, llm_context: llm.LLMContext
) -> None:
    from homeassistant.components import conversation
    from homeassistant.helpers import chat_session

    with (
        chat_session.async_get_chat_session(hass, None, context=Context()) as session,
        conversation.async_get_chat_log(hass, session) as chat_log,
    ):
        chat_log.async_add_user_content(
            conversation.UserContent(content="slå på varmepumpa om 15 minutter")
        )
        result = await call(
            hass,
            llm_context,
            "fuops__schedule",
            when="om 15 minutter",
            action="input_boolean.turn_on",
            name="Varmepumpe",
        )
    plan = manager.plans[str(result.data["plan_id"])]
    assert plan.utterance == "slå på varmepumpa om 15 minutter"


async def test_tool_schemas_convert_for_agents(
    hass: HomeAssistant, manager: FuopsManager, llm_context: llm.LLMContext
) -> None:
    """Agents turn tool parameters into OpenAPI, like the OpenRouter agent does."""
    import probatio

    api = await llm.async_get_api(hass, llm.LLM_API_ASSIST, llm_context)
    for tool in api.tools:
        if not tool.name.startswith("fuops__"):
            continue
        schema = probatio.to_openapi(
            tool.parameters,
            custom_serializer=api.custom_serializer,
            openapi_version="3.1.0",
        )
        assert schema["type"] == "object"
        if tool.name == "fuops__schedule":
            assert schema["required"] == ["action"]
            assert schema["properties"]["duration"]["type"] == "string"
            assert schema["properties"]["data"]["type"] == "object"
            assert schema["properties"]["domain"]["type"] == "array"
            assert "exactly as said" in schema["properties"]["when"]["description"]
        if tool.name == "fuops__remind":
            assert schema["required"] == ["message"]
            assert schema["properties"]["event"]["enum"] == ["arrive", "leave"]
