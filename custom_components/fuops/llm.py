"""Voice tools for conversation agents that use the Assist API (DESIGN §8).

Home Assistant collects these from every integration's ``llm.py`` and gives them
to any agent with "Device control" (Assist) enabled, together with a short prompt
line. Targets are resolved with the Assist matcher, so only entities exposed to
the assistant can be planned, listed or cancelled by voice.
"""

from __future__ import annotations

from typing import Any, override

from homeassistant.components.conversation import UserContent
from homeassistant.components.conversation.chat_log import current_chat_log
from homeassistant.components.homeassistant import async_should_expose
from homeassistant.components.llm import LLMTools
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import intent, llm
import probatio

from .const import DOMAIN
from .manager import FuopsManager
from .models import Plan, PlanSource
from .planner import (
    PlanRequest,
    RemindRequest,
    async_plan,
    async_remind,
    parse_time,
    plan_summary,
)
from .validator import FuopsValidationError, TargetQuery

PROMPT = (
    "Planned actions (FUOPS): for any request to do something later or at a "
    "future time (in some minutes or hours, tomorrow, on a weekday, on a date, at "
    "a clock time), always call fuops__schedule and pass the user's own time "
    'words unchanged in `when`. For "for N hours" (do it, then undo it), also '
    "pass the duration words in `duration`. For a request to be reminded later, "
    'call fuops__remind the same way; for "when I get home" or "when Kari '
    'leaves", give `person` and `event` instead of `when`. Never calculate dates '
    "or times yourself, and "
    "never use intent__schedule_command or timers to run commands later. Use "
    "fuops__list and fuops__cancel to read or cancel planned actions and "
    "reminders. Confirm with the time given in the tool result."
)

TARGET_FIELDS: dict[Any, Any] = {
    probatio.Optional("name", description="Name or alias of the device or entity"): str,
    probatio.Optional("area", description="Area name"): str,
    probatio.Optional("floor", description="Floor name"): str,
    probatio.Optional(
        "domain", description="Entity domains, like ['light'] or ['climate']"
    ): [str],
    probatio.Optional("device_class", description="Device classes"): [str],
    probatio.Optional("entity_id", description="Exact entity IDs, only if known"): [
        str
    ],
}


def _query(args: dict[str, Any]) -> TargetQuery:
    return TargetQuery(
        entity_ids=list(args.get("entity_id") or []),
        name=args.get("name") or None,
        area=args.get("area") or None,
        floor=args.get("floor") or None,
        domains=list(args.get("domain") or []),
        device_classes=list(args.get("device_class") or []),
    )


def _error(err: FuopsValidationError) -> llm.ToolResult:
    data: dict[str, Any] = {"error": err.code, "message": err.message}
    if err.candidates:
        data["candidates"] = err.candidates
    return llm.ToolResult(data=data, error=True)


def _manager(hass: HomeAssistant) -> FuopsManager | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        return None
    manager: FuopsManager = entries[0].runtime_data.manager
    return manager


def _not_loaded() -> llm.ToolResult:
    return _error(FuopsValidationError("not_loaded", "FUOPS is not set up"))


def _utterance() -> str | None:
    """Return what the user said in this conversation turn, if known."""
    chat_log = current_chat_log.get()
    if chat_log is None:
        return None
    for content in reversed(chat_log.content):
        if isinstance(content, UserContent):
            return content.content
    return None


def _language(hass: HomeAssistant, llm_context: llm.LLMContext) -> str:
    language = llm_context.language
    if not language or language == "*":
        return hass.config.language
    return language


def _exposed_entities(
    hass: HomeAssistant, llm_context: llm.LLMContext, query: TargetQuery
) -> list[str] | None:
    """Return the exposed entities a list/cancel query names, or None for all."""
    if not (query.entity_ids or query.name or query.area or query.floor):
        return None
    found = [
        entity_id
        for entity_id in query.entity_ids
        if async_should_expose(hass, llm_context.assistant, entity_id)
    ]
    if query.name or query.area or query.floor:
        result = intent.async_match_targets(
            hass,
            intent.MatchTargetsConstraints(
                name=query.name,
                area_name=query.area,
                floor_name=query.floor,
                domains=query.domains or None,
                assistant=llm_context.assistant,
                allow_duplicate_names=True,
            ),
            llm.async_get_match_preferences(hass, llm_context),
        )
        found.extend(state.entity_id for state in result.states)
    return found


def _visible(hass: HomeAssistant, llm_context: llm.LLMContext, plan: Plan) -> bool:
    """Voice may only see plans whose targets are all exposed."""
    return all(
        async_should_expose(hass, llm_context.assistant, entity_id)
        for entity_id in plan.entity_ids
    )


class ScheduleTool(llm.Tool):
    """Plan an action for later."""

    name = f"{DOMAIN}__schedule"
    title = "Plan an action"
    description = (
        "Plans ANY delayed or future action: use it for every request to do "
        "something later, like in 15 minutes, in an hour, tomorrow at half past "
        "three, on Thursday, or on 24 December at 16. Pass the user's own time "
        "words in `when`, unchanged and in the user's language; never compute a "
        "date or time. `action` is a Home Assistant action like light.turn_on, "
        "climate.set_hvac_mode or input_select.select_option, with its `data`. "
        "Name the target like for device control (name, area, floor, domain). "
        "Everything is checked now: on an error, tell the user what is wrong and "
        "do not retry with guessed values. On success, confirm the time from "
        "`due_text` and mention any assumptions or warnings. For a request to do "
        "something for a while ('slå på varmeovnen i to timer'), pass the "
        "duration words in `duration`: FUOPS undoes the action afterwards (see "
        "`undo` in the result). Leave out `when` to start right away."
    )
    annotations = llm.ToolAnnotations(destructive=False, open_world=False)
    integration = DOMAIN
    parameters = probatio.Schema(
        {
            probatio.Optional(
                "when",
                description="The user's time words exactly as said, e.g. "
                "'om 15 minutter' or 'i morgen klokka halv fire'. Leave out only "
                "with `duration`, to start now",
            ): str,
            probatio.Optional(
                "duration",
                description="For how long, in the user's words, e.g. 'to timer'. "
                "The action is undone afterwards",
            ): str,
            probatio.Required(
                "action", description="Action as domain.action, e.g. light.turn_on"
            ): str,
            probatio.Optional(
                "data", description="The action's data, e.g. {'brightness_pct': 50}"
            ): dict,
            **TARGET_FIELDS,
        }
    )

    @override
    async def async_call(
        self,
        hass: HomeAssistant,
        tool_input: llm.ToolInput,
        llm_context: llm.LLMContext,
    ) -> llm.ToolResult:
        """Plan the action."""
        if (manager := _manager(hass)) is None:
            return _not_loaded()
        args = tool_input.tool_args
        request = PlanRequest(
            when=str(args["when"]) if args.get("when") else None,
            duration=str(args["duration"]) if args.get("duration") else None,
            action=str(args["action"]),
            data=dict(args.get("data") or {}),
            source=PlanSource.VOICE,
            context=llm_context.context,
            language=_language(hass, llm_context),
            query=_query(args),
            assistant=llm_context.assistant,
            preferences=llm.async_get_match_preferences(hass, llm_context),
            utterance=_utterance(),
        )
        try:
            return llm.ToolResult(data=await async_plan(manager, request))
        except FuopsValidationError as err:
            return _error(err)


class RemindTool(llm.Tool):
    """Send a reminder later."""

    name = f"{DOMAIN}__remind"
    title = "Plan a reminder"
    description = (
        "Plans a reminder that is sent as a notification at a future time: use "
        "it for every request to be reminded, like 'remind me to take out the "
        "trash in 15 minutes' or 'reminder about the dentist on Friday at 9'. "
        "Pass the user's own time words in `when`, unchanged and in the user's "
        "language; never compute a date or time. `message` is what to remind "
        "about, in the user's language, without the time. `title` is a short "
        "title (2 to 4 words). Leave out `receiver` when the user means "
        "themselves; give it only when the user names another person. For a "
        "reminder when someone arrives or leaves ('minn meg på pakken når jeg "
        "kommer hjem', 'når Kari drar hjemmefra'), leave out `when` and give "
        "`person` ('meg' for the user), `event` and, if not home, `zone`. "
        "`until` (e.g. 'i dag') drops it if it has not happened by then. On an "
        "error, tell the user what is wrong. On success, confirm the time from "
        "`due_text` and who gets it."
    )
    annotations = llm.ToolAnnotations(destructive=False, open_world=True)
    integration = DOMAIN
    parameters = probatio.Schema(
        {
            probatio.Optional(
                "when",
                description="The user's time words exactly as said, e.g. "
                "'om 15 minutter' or 'i morgen klokka åtte'. Leave out for a "
                "person reminder",
            ): str,
            probatio.Optional(
                "person",
                description="Person reminders: whose arrival or departure; 'meg' "
                "for the user",
            ): str,
            probatio.Optional(
                "event", description="Person reminders: arrive or leave"
            ): probatio.In(["arrive", "leave"]),
            probatio.Optional(
                "zone", description="Person reminders: the place, if not home"
            ): str,
            probatio.Optional(
                "until",
                description="Person reminders: the user's words for when to give "
                "up, e.g. 'i dag'",
            ): str,
            probatio.Required(
                "message", description="What to remind about, without the time"
            ): str,
            probatio.Optional("title", description="A short title"): str,
            probatio.Optional(
                "receiver", description="Name of another person to remind"
            ): str,
        }
    )

    @override
    async def async_call(
        self,
        hass: HomeAssistant,
        tool_input: llm.ToolInput,
        llm_context: llm.LLMContext,
    ) -> llm.ToolResult:
        """Plan the reminder."""
        if (manager := _manager(hass)) is None:
            return _not_loaded()
        args = tool_input.tool_args
        request = RemindRequest(
            when=str(args["when"]) if args.get("when") else None,
            person=args.get("person"),
            event=args.get("event"),
            zone=args.get("zone"),
            until=args.get("until"),
            message=str(args["message"]),
            title=args.get("title"),
            receiver=args.get("receiver"),
            source=PlanSource.VOICE,
            context=llm_context.context,
            language=_language(hass, llm_context),
            device_id=llm_context.device_id,
            utterance=_utterance(),
        )
        try:
            return llm.ToolResult(data=await async_remind(manager, request))
        except FuopsValidationError as err:
            return _error(err)


class ListTool(llm.Tool):
    """Read the planned actions."""

    name = f"{DOMAIN}__list"
    title = "List planned actions"
    description = (
        "Lists actions and reminders that are planned for later, soonest first. "
        "Optionally only those for a named device or area."
    )
    annotations = llm.ToolAnnotations(
        read_only=True, destructive=False, idempotent=True, open_world=False
    )
    integration = DOMAIN
    parameters = probatio.Schema(TARGET_FIELDS)

    @override
    async def async_call(
        self,
        hass: HomeAssistant,
        tool_input: llm.ToolInput,
        llm_context: llm.LLMContext,
    ) -> llm.ToolResult:
        """Return the active plans the assistant may see."""
        if (manager := _manager(hass)) is None:
            return _not_loaded()
        entities = _exposed_entities(hass, llm_context, _query(tool_input.tool_args))
        plans = (
            manager.active_plans() if entities is None else manager.plans_for(entities)
        )
        return llm.ToolResult(
            data={
                "plans": [
                    plan_summary(plan, manager)
                    for plan in plans
                    if _visible(hass, llm_context, plan)
                ]
            }
        )


class CancelTool(llm.Tool):
    """Cancel a planned action."""

    name = f"{DOMAIN}__cancel"
    title = "Cancel a planned action"
    description = (
        "Cancels one planned action or reminder: give its plan_id, or the "
        "device/area, or words from the reminder in `text`, and optionally the "
        "user's time words in `when`. If several plans match, nothing is "
        "cancelled and the candidates are returned: ask the user which one."
    )
    annotations = llm.ToolAnnotations(destructive=True, open_world=False)
    integration = DOMAIN
    parameters = probatio.Schema(
        {
            probatio.Optional("plan_id", description="The plan to cancel"): str,
            probatio.Optional(
                "when", description="The user's time words for the plan"
            ): str,
            probatio.Optional(
                "text", description="Words from the reminder to cancel"
            ): str,
            **TARGET_FIELDS,
        }
    )

    @override
    async def async_call(
        self,
        hass: HomeAssistant,
        tool_input: llm.ToolInput,
        llm_context: llm.LLMContext,
    ) -> llm.ToolResult:
        """Cancel exactly one plan, or return the candidates."""
        if (manager := _manager(hass)) is None:
            return _not_loaded()
        args = tool_input.tool_args
        try:
            candidates = self._candidates(hass, manager, llm_context, args)
        except FuopsValidationError as err:
            return _error(err)
        if not candidates:
            return _error(
                FuopsValidationError("no_matching_plan", "No planned action matched")
            )
        if len(candidates) > 1:
            return llm.ToolResult(
                data={
                    "error": "several_plans",
                    "message": "Several planned actions match; nothing was cancelled",
                    "candidates": [plan_summary(plan, manager) for plan in candidates],
                },
                error=True,
            )
        plan = await manager.async_cancel(
            candidates[0].plan_id, manager.notifier.text("reason_cancelled_voice")
        )
        return llm.ToolResult(data={"cancelled": plan_summary(plan, manager)})

    @staticmethod
    def _candidates(
        hass: HomeAssistant,
        manager: FuopsManager,
        llm_context: llm.LLMContext,
        args: dict[str, Any],
    ) -> list[Plan]:
        if plan_id := args.get("plan_id"):
            plan = manager.get(str(plan_id))
            if not plan.is_active or not _visible(hass, llm_context, plan):
                return []
            return [plan]
        entities = _exposed_entities(hass, llm_context, _query(args))
        plans = (
            manager.active_plans() if entities is None else manager.plans_for(entities)
        )
        plans = [plan for plan in plans if _visible(hass, llm_context, plan)]
        # Cancelling a first step also cancels its undo steps.
        ids = {plan.plan_id for plan in plans}
        plans = [
            plan
            for plan in plans
            if plan.undo is None or plan.undo.parent_id not in ids
        ]
        if text := str(args.get("text") or "").strip().casefold():
            plans = [
                plan
                for plan in plans
                if plan.is_reminder
                and text in f"{plan.title} {plan.message}".casefold()
            ]
        if when := args.get("when"):
            due = parse_time(manager, str(when), _language(hass, llm_context)).due
            plans = [
                plan for plan in plans if abs((plan.due_utc - due).total_seconds()) < 60
            ]
        return plans


@callback
def async_get_tools(
    hass: HomeAssistant, llm_context: llm.LLMContext, api_id: str
) -> LLMTools | None:
    """Offer the FUOPS tools on the Assist API while FUOPS is loaded."""
    if api_id != llm.LLM_API_ASSIST or _manager(hass) is None:
        return None
    return LLMTools(
        tools=[ScheduleTool(), RemindTool(), ListTool(), CancelTool()], prompt=PROMPT
    )
