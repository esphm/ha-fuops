"""Send "<command> in <delay>" voice requests to the AI agent (option, default on).

With "prefer handling commands locally", Home Assistant's built-in timer intent
takes requests like "turn on the heater in 15 minutes" before the pipeline's AI
agent sees them, and keeps the command in memory as free text. A conversation
trigger runs before local intents, so FUOPS registers one for these phrases (the
templates come from the time parser plugins) and hands the sentence to the
pipeline's agent, which plans it with fuops__schedule.

For the built-in agent (no AI), the request is passed on to the built-in timer,
so those pipelines behave as before.
"""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.components import conversation
from homeassistant.core import CALLBACK_TYPE, Context, HomeAssistant
from homeassistant.helpers import intent
from homeassistant.helpers.script import ScriptRunResult
from homeassistant.helpers.trigger import (
    async_initialize_triggers,
    async_validate_trigger_config,
)
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .manager import FuopsManager
from .timeparse import TimeKind, TimeParseError, get_parser, supported_languages

_LOGGER = logging.getLogger(__name__)

BUILT_IN_AGENTS = frozenset({conversation.HOME_ASSISTANT_AGENT, "homeassistant"})


def trigger_sentences() -> list[str]:
    """Return the trigger templates of every language plugin."""
    return [
        sentence
        for language in supported_languages()
        for sentence in get_parser(language).delay_trigger_sentences
    ]


def _speech(response: intent.IntentResponse) -> str:
    return str(response.speech.get("plain", {}).get("speech", ""))


def _delay_seconds(
    manager: FuopsManager, language: str, sentence: str, command: str
) -> int | None:
    """Return the delay after the command in seconds, or None if not a delay."""
    delay_text = sentence.strip()[len(command.strip()) :].strip()
    try:
        parsed = get_parser(language).parse(
            delay_text, dt_util.now(), manager.settings.parse_options
        )
    except TimeParseError:
        return None
    if parsed.kind is not TimeKind.RELATIVE:
        return None
    return round((parsed.due - dt_util.now()) / timedelta(seconds=1))


async def async_handle_delayed_command(
    hass: HomeAssistant, manager: FuopsManager, trigger: dict[str, Any]
) -> str:
    """Answer a "<command> in <delay>" request and return the speech."""
    user_input: dict[str, Any] = trigger.get("user_input") or {}
    sentence = str(trigger.get("sentence", ""))
    raw_context = user_input.get("context") or {}
    context = Context(
        user_id=raw_context.get("user_id"), parent_id=raw_context.get("id")
    )
    language = user_input.get("language") or hass.config.language
    agent_id = user_input.get("agent_id")

    if agent_id and agent_id not in BUILT_IN_AGENTS:
        result = await conversation.async_converse(
            hass,
            sentence,
            conversation_id=None,
            context=context,
            language=language,
            agent_id=agent_id,
            device_id=user_input.get("device_id"),
            satellite_id=user_input.get("satellite_id"),
        )
        return _speech(result.response)

    # The built-in agent cannot plan: keep Home Assistant's own delayed command.
    command = str((trigger.get("slots") or {}).get("command", "")).strip()
    seconds = _delay_seconds(manager, language, sentence, command)
    if not command or seconds is None or seconds <= 0:
        return ""
    try:
        response = await intent.async_handle(
            hass,
            DOMAIN,
            intent.INTENT_START_TIMER,
            {
                "conversation_command": {"value": command},
                "seconds": {"value": seconds},
            },
            text_input=sentence,
            context=context,
            language=language,
            assistant=conversation.DOMAIN,
            device_id=user_input.get("device_id"),
            satellite_id=user_input.get("satellite_id"),
            conversation_agent_id=agent_id,
        )
    except intent.IntentError as err:
        return str(err)
    return _speech(response)


async def async_setup_routing(
    hass: HomeAssistant, manager: FuopsManager
) -> CALLBACK_TYPE | None:
    """Register the conversation trigger; return a function that removes it."""

    async def action(
        run_variables: dict[str, Any], context: Context | None = None
    ) -> ScriptRunResult:
        speech = await async_handle_delayed_command(
            hass, manager, run_variables["trigger"]
        )
        # None lets Home Assistant give its usual answer instead of silence.
        return ScriptRunResult(
            conversation_response=speech or None, service_response=None, variables={}
        )

    config = await async_validate_trigger_config(
        hass, [{"platform": "conversation", "command": trigger_sentences()}]
    )
    return await async_initialize_triggers(
        hass,
        config,
        action,
        DOMAIN,
        "FUOPS delayed commands",
        _LOGGER.log,
    )
