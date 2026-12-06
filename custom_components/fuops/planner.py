"""The one path from a request to a saved plan, for actions and voice tools."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from homeassistant.core import Context
from homeassistant.helpers import intent
from homeassistant.util import dt as dt_util

from .manager import FuopsManager, NewPlan
from .models import Plan, PlanSource
from .notifier import format_time
from .receivers import check_receiver, resolve_receiver
from .timeparse import ParsedTime, TimeParseError, get_parser
from .validator import FuopsValidationError, TargetQuery


@dataclass(slots=True)
class PlanRequest:
    """A request to plan an action."""

    when: str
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


async def async_plan(manager: FuopsManager, request: PlanRequest) -> dict[str, Any]:
    """Check everything, save the plan and return the response."""
    if not manager.started:
        raise FuopsValidationError(
            "not_started", "FUOPS is still starting; try again in a moment"
        )
    parsed = parse_time(manager, request.when, request.language)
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
    plan = await manager.async_create(
        checked,
        NewPlan(
            due=parsed.due,
            when_text=request.when,
            source=request.source,
            context=request.context,
            utterance=request.utterance,
            language=request.language,
            assumptions=tuple(a.value for a in parsed.assumptions),
            created_by_name=await _user_name(manager, user_id),
        ),
    )
    return {
        **plan_summary(plan),
        "assumptions": [a.value for a in parsed.assumptions],
        "warnings": checked.warnings,
        "other_plans_for_targets": [
            plan_summary(other)
            for other in manager.plans_for(plan.entity_ids, exclude=plan.plan_id)
        ],
    }


@dataclass(slots=True)
class RemindRequest:
    """A request to send a reminder later."""

    when: str
    message: str
    source: PlanSource
    context: Context | None
    language: str
    title: str | None = None
    receiver: str | None = None
    """Receiver name; empty or "meg" means the asking person's or the default."""
    device_id: str | None = None
    utterance: str | None = None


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
    parsed = parse_time(manager, request.when, request.language)
    receiver = resolve_receiver(
        manager.entry,
        request.receiver,
        request.context.user_id if request.context else None,
        request.device_id,
    )
    warnings: list[str] = []
    if warning := check_receiver(manager.hass, receiver):
        warnings.append(warning)
    plan = await manager.async_create_reminder(
        receiver,
        title,
        message,
        NewPlan(
            due=parsed.due,
            when_text=request.when,
            source=request.source,
            context=request.context,
            utterance=request.utterance,
            language=request.language,
            assumptions=tuple(a.value for a in parsed.assumptions),
            created_by_name=await _user_name(
                manager, request.context.user_id if request.context else None
            ),
        ),
        warnings,
    )
    return {
        **plan_summary(plan),
        "assumptions": [a.value for a in parsed.assumptions],
        "warnings": warnings,
    }


async def _user_name(manager: FuopsManager, user_id: str | None) -> str | None:
    if user_id is None:
        return None
    user = await manager.hass.auth.async_get_user(user_id)
    return user.name if user else None


def plan_summary(plan: Plan) -> dict[str, Any]:
    """Return the public view of a plan, for responses, tools and sensors."""
    if plan.is_reminder:
        return {
            "plan_id": plan.plan_id,
            "kind": plan.kind.value,
            "state": plan.state.value,
            "due": dt_util.as_local(plan.due_utc).isoformat(),
            "due_text": format_time(plan.due_utc),
            "summary": plan.summary,
            "message": plan.message,
            "receiver": plan.receiver_name,
            "next_attempt": None
            if plan.next_attempt_utc is None
            else dt_util.as_local(plan.next_attempt_utc).isoformat(),
        }
    return {
        "plan_id": plan.plan_id,
        "kind": plan.kind.value,
        "state": plan.state.value,
        "due": dt_util.as_local(plan.due_utc).isoformat(),
        "due_text": format_time(plan.due_utc),
        "summary": plan.summary,
        "action": plan.action,
        "entity_ids": plan.entity_ids,
        "next_attempt": None
        if plan.next_attempt_utc is None
        else dt_util.as_local(plan.next_attempt_utc).isoformat(),
    }
