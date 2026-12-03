"""Routing "<command> om <delay>" to the AI agent."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.components import conversation
from homeassistant.components.intent.const import TIMER_DATA
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import intent
from pytest_homeassistant.common import MockConfigEntry

from custom_components.fuops.const import CONF_ROUTE_DELAYED, DOMAIN
from custom_components.fuops.manager import FuopsManager
from custom_components.fuops.route import (
    async_handle_delayed_command,
    trigger_sentences,
)


def trigger(agent_id: str | None, sentence: str, command: str) -> dict[str, Any]:
    return {
        "sentence": sentence,
        "slots": {"command": command},
        "user_input": {
            "text": sentence,
            "context": Context().as_dict(),
            "language": "nb",
            "agent_id": agent_id,
            "device_id": "satellite-device",
            "satellite_id": None,
        },
    }


def test_sentences() -> None:
    assert "{command} om (et|ett|en|tre) kvarter" in trigger_sentences()


async def test_ai_agent_gets_the_whole_sentence(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    response = intent.IntentResponse(language="nb")
    response.async_set_speech("Ok, klokka 16:14.")
    result = conversation.ConversationResult(response=response)
    with patch(
        "custom_components.fuops.route.conversation.async_converse",
        AsyncMock(return_value=result),
    ) as converse:
        speech = await async_handle_delayed_command(
            hass,
            manager,
            trigger(
                "conversation.openai",
                "slå på varmepumpa om 15 minutter",
                "slå på varmepumpa",
            ),
        )
    assert speech == "Ok, klokka 16:14."
    args = converse.call_args
    assert args.args[1] == "slå på varmepumpa om 15 minutter"
    assert args.kwargs["agent_id"] == "conversation.openai"
    assert args.kwargs["device_id"] == "satellite-device"
    assert args.kwargs["conversation_id"] is None


async def test_built_in_agent_keeps_the_timer(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    await async_handle_delayed_command(
        hass,
        manager,
        trigger(
            conversation.HOME_ASSISTANT_AGENT,
            "slå på varmepumpa om et kvarter",
            "slå på varmepumpa",
        ),
    )
    timers = list(hass.data[TIMER_DATA].timers.values())
    assert len(timers) == 1
    assert timers[0].conversation_command == "slå på varmepumpa"
    assert timers[0].seconds == 900


async def test_built_in_agent_with_an_unreadable_delay(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    speech = await async_handle_delayed_command(
        hass,
        manager,
        trigger(None, "slå på varmepumpa om litt minutter", "slå på varmepumpa"),
    )
    assert speech == ""
    assert not hass.data[TIMER_DATA].timers


async def test_end_to_end_through_the_default_agent(
    hass: HomeAssistant, manager: FuopsManager
) -> None:
    """The trigger catches the phrase before the built-in timer sentence does."""
    with patch(
        "custom_components.fuops.route.async_handle_delayed_command",
        AsyncMock(return_value="handled by FUOPS"),
    ) as handled:
        result = await conversation.async_converse(
            hass, "slå på varmepumpa om 15 minutter", None, Context(), language="nb"
        )
    assert handled.called
    assert result.response.speech["plain"]["speech"] == "handled by FUOPS"


async def test_option_off_registers_nothing(
    hass: HomeAssistant, devices: None, notifications: dict[str, Any]
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"calendar_mode": "own"},
        options={CONF_ROUTE_DELAYED: False},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.fuops.async_setup_routing") as setup_routing:
        assert await hass.config_entries.async_setup(entry.entry_id)
    assert not setup_routing.called
