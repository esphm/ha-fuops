"""The one path from a request to a saved plan, for actions and voice tools."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any

from homeassistant.core import Context
from homeassistant.helpers import intent
from homeassistant.util import dt as dt_util

from .const import MAX_DURATION, MIN_DURATION
from .manager import FuopsManager, NewPlan
from .models import NO_EXPIRY, Plan, PlanSource, Trigger, TriggerEvent
from .notifier import format_time
from .receivers import check_receiver, resolve_receiver
from .timeparse import ParsedTime, TimeKind, TimeParseError, get_parser
from .triggers import already_there_warning, is_valid, resolve_person, resolve_zone
from .validator import FuopsValidationError, TargetQuery, async_undo_steps

# "until" words that mean the end of a day.
END_OF_TODAY = frozenset({"i dag", "idag", "today", "i kveld", "tonight"})
END_OF_TOMORROW = frozenset({"i morgen", "imorgen", "tomorrow"})
# Words before a duration that the parser does not need ("i to timer").
DURATION_PREFIXES = ("i ", "for ", "om ")


@dataclass(slots=True)
class PlanRequest:
    """A request to plan an action."""

    when: str | None
    """None: run now (only together with ``duration``)."""
    action: str
    data: Mapping[str, Any]
    source: PlanSource
    context: Context | None
    language: str
    entity_ids: list[str] = field(default_factory=list)
    query: TargetQuery | None = None
    """Voice requests: resolved with the Assist matcher, exposed entities only."""
    assistant: str = "conversation"
    preferences: intent.MatchTargetsPreferences | None = None
    utterance: str | None = None
    duration: str | timedelta | None = None
    """For how long: the action is undone afterwards."""


def parse_time(manager: FuopsManager, when: str, language: str) -> ParsedTime:
    """Parse a time phrase with the configured options, or raise."""
    try:
        return get_parser(language).parse(
            when, dt_util.now(), manager.settings.parse_options
        )
    except TimeParseError as err:
        error = FuopsValidationError(f"time_{err.reason.value}", err.message)
        error.placeholders = dict(err.placeholders)
        raise error from None


def parse_duration(
    manager: FuopsManager, duration: str | timedelta, language: str
) -> timedelta:
    """Return a duration like "to timer" or a timedelta, or raise."""
    if isinstance(duration, timedelta):
        value = duration
    else:
        text = duration.strip()
        for prefix in DURATION_PREFIXES:
            if text.casefold().startswith(prefix):
                text = text[len(prefix) :]
                break
        now = dt_util.now()
        try:
            parsed = get_parser(language).parse(
                f"om {text}", now, manager.settings.parse_options
            )
        except TimeParseError:
            parsed = None
        if parsed is None or parsed.kind is not TimeKind.RELATIVE:
            raise FuopsValidationError(
                "invalid_duration",
                f"'{duration}' is not a duration, like 'to timer'",
                duration=str(duration),
            )
        value = parsed.due - now
    if not MIN_DURATION <= value <= MAX_DURATION:
        raise FuopsValidationError(
            "duration_out_of_range",
            "The duration must be between 1 minute and 365 days",
            duration=str(duration),
        )
    return value


async def async_plan(manager: FuopsManager, request: PlanRequest) -> dict[str, Any]:
    """Check everything, save the plan and return the response."""
    if not manager.started:
        raise FuopsValidationError(
            "not_started", "FUOPS is still starting; try again in a moment"
        )
    duration = (
        None
        if request.duration in (None, "")
        else parse_duration(manager, request.duration, request.language)
    )
    if request.when:
        parsed: ParsedTime | None = parse_time(manager, request.when, request.language)
    elif duration is not None:
        parsed = None  # Run now, and undo after the duration.
    else:
        raise FuopsValidationError("when_required", "Say when the action should run")
    validator = manager.validator
    description = await validator.async_check_action(request.action)
    user_id = request.context.user_id if request.context else None
    if request.query is not None:
        entity_ids = validator.resolve_voice_targets(
            request.action,
            description,
            request.query,
            request.preferences,
            request.assistant,
        )
    else:
        entity_ids = list(dict.fromkeys(request.entity_ids))
    # The plan runs as this user later, so check now instead of failing then.
    await validator.async_check_permissions(user_id, entity_ids)
    checked = await validator.async_check(
        request.action, entity_ids, request.data, description
    )
    steps = None if duration is None else await async_undo_steps(validator, checked)
    assumptions = [a.value for a in parsed.assumptions] if parsed else []
    plan = await manager.async_create(
        checked,
        NewPlan(
            due=parsed.due if parsed else dt_util.now(),
            when_text=request.when or "",
            source=request.source,
            context=request.context,
            utterance=request.utterance,
            language=request.language,
            assumptions=tuple(assumptions),
            created_by_name=await _user_name(manager, user_id),
            immediate=parsed is None,
        ),
        steps,
        duration,
    )
    undo = manager.undo_steps(plan.plan_id)
    undo_ids = {step.plan_id for step in undo}
    response: dict[str, Any] = {
        **plan_summary(plan, manager),
        "assumptions": assumptions,
        "warnings": checked.warnings,
        "other_plans_for_targets": [
            plan_summary(other, manager)
            for other in manager.plans_for(plan.entity_ids, exclude=plan.plan_id)
            if other.plan_id not in undo_ids
        ],
    }
    if undo:
        response["undo"] = [plan_summary(step, manager) for step in undo]
    return response


@dataclass(slots=True)
class RemindRequest:
    """A request to send a reminder later."""

    when: str | None
    """None for a person reminder."""
    message: str
    source: PlanSource
    context: Context | None
    language: str
    title: str | None = None
    receiver: str | None = None
    """Receiver name; empty or "meg" means the asking person's or the default."""
    device_id: str | None = None
    utterance: str | None = None
    person: str | None = None
    """Person reminders: whose arrival or departure; "meg" is the asking person."""
    event: str | None = None
    """Person reminders: ``arrive`` or ``leave``."""
    zone: str | None = None
    """Person reminders: the zone; empty means home."""
    until: str | None = None
    """Person reminders: drop the reminder if not sent by then."""
    due: datetime | None = None
    """An exact time instead of a phrase (the to-do list)."""


async def async_remind(manager: FuopsManager, request: RemindRequest) -> dict[str, Any]:
    """Check everything, save the reminder and return the response."""
    if not manager.started:
        raise FuopsValidationError(
            "not_started", "FUOPS is still starting; try again in a moment"
        )
    message = request.message.strip()
    if not message:
        raise FuopsValidationError("empty_message", "Say what the reminder is about")
    title = (request.title or "").strip() or message
    user_id = request.context.user_id if request.context else None
    is_person = bool(request.person or request.event or request.zone)
    if is_person and request.when:
        raise FuopsValidationError(
            "time_and_person",
            "Give either a time or a person's arrival or departure, not both",
        )
    if not is_person and not request.when and request.due is None:
        raise FuopsValidationError("when_required", "Say when to remind")
    receiver = resolve_receiver(
        manager.entry, request.receiver, user_id, request.device_id
    )
    warnings: list[str] = []
    if warning := check_receiver(manager.hass, receiver):
        warnings.append(warning)
    trigger: Trigger | None = None
    if is_person:
        trigger, due, assumptions = _person_trigger(manager, request, receiver, user_id)
        when_text = request.until or ""
        if warning := already_there_warning(trigger, trigger.last_state):
            warnings.append(warning)
    elif request.due is not None:
        due, when_text = request.due, dt_util.as_local(request.due).isoformat()
        assumptions = []
    else:
        parsed = parse_time(manager, str(request.when), request.language)
        due, when_text = parsed.due, str(request.when)
        assumptions = [a.value for a in parsed.assumptions]
    plan = await manager.async_create_reminder(
        receiver,
        title,
        message,
        NewPlan(
            due=due,
            when_text=when_text,
            source=request.source,
            context=request.context,
            utterance=request.utterance,
            language=request.language,
            assumptions=tuple(assumptions),
            created_by_name=await _user_name(manager, user_id),
        ),
        warnings,
        trigger=trigger,
    )
    return {
        **plan_summary(plan, manager),
        "assumptions": assumptions,
        "warnings": warnings,
    }


def _person_trigger(
    manager: FuopsManager,
    request: RemindRequest,
    receiver: Any,
    user_id: str | None,
) -> tuple[Trigger, datetime, list[str]]:
    """Return the trigger, its expiry (or NO_EXPIRY) and the assumptions."""
    hass = manager.hass
    try:
        event = TriggerEvent((request.event or TriggerEvent.ARRIVE).strip().lower())
    except ValueError:
        raise FuopsValidationError(
            "invalid_event",
            "The person event must be 'arrive' or 'leave'",
            event=str(request.event),
        ) from None
    person = resolve_person(hass, request.person, user_id, receiver)
    zone_id, zone_state, zone_name = resolve_zone(hass, request.zone)
    assumptions: list[str] = []
    due = NO_EXPIRY
    if request.until:
        due = _until(manager, request.until, request.language)
        assumptions.append("expires")
    return (
        Trigger(
            entity_id=person.entity_id,
            event=event,
            zone_entity_id=zone_id,
            zone_state=zone_state,
            person_name=str(person.attributes.get("friendly_name") or person.entity_id),
            zone_name=zone_name,
            last_state=person.state if is_valid(person.state) else None,
            has_expiry=due is not NO_EXPIRY,
        ),
        due,
        assumptions,
    )


def _until(manager: FuopsManager, until: str, language: str) -> datetime:
    """Return the expiry: "i dag" is the end of today, or a time phrase."""
    words = " ".join(until.strip().casefold().split())
    today = dt_util.now().date()
    end = time(23, 59, 59)
    if words in END_OF_TODAY:
        return dt_util.as_utc(
            datetime.combine(today, end).replace(tzinfo=dt_util.get_default_time_zone())
        )
    if words in END_OF_TOMORROW:
        return dt_util.as_utc(
            datetime.combine(today + timedelta(days=1), end).replace(
                tzinfo=dt_util.get_default_time_zone()
            )
        )
    return parse_time(manager, until, language).due


async def _user_name(manager: FuopsManager, user_id: str | None) -> str | None:
    if user_id is None:
        return None
    user = await manager.hass.auth.async_get_user(user_id)
    return user.name if user else None


def plan_summary(plan: Plan, manager: FuopsManager) -> dict[str, Any]:
    """Return the public view of a plan, for responses, tools and sensors."""
    waiting = plan.awaits_trigger
    common: dict[str, Any] = {
        "plan_id": plan.plan_id,
        "kind": plan.kind.value,
        "state": plan.state.value,
        "due": None if waiting else dt_util.as_local(plan.due_utc).isoformat(),
        "due_text": format_time(plan.due_utc),
        "summary": plan.summary,
    }
    if plan.trigger is not None:
        trigger = plan.trigger
        common["trigger"] = {
            "person": trigger.entity_id,
            "event": trigger.event.value,
            "zone": trigger.zone_entity_id,
            "expires": dt_util.as_local(plan.due_utc).isoformat()
            if waiting and trigger.has_expiry
            else None,
        }
        if waiting:
            common["due_text"] = manager.notifier.due_text(plan)
    if plan.undo is not None:
        common["undoes"] = plan.undo.parent_id
    common["next_attempt"] = (
        None
        if plan.next_attempt_utc is None
        else dt_util.as_local(plan.next_attempt_utc).isoformat()
    )
    if plan.is_reminder:
        return {**common, "message": plan.message, "receiver": plan.receiver_name}
    return {**common, "action": plan.action, "entity_ids": plan.entity_ids}
