"""The planned action and its states."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from homeassistant.util import dt as dt_util


class PlanState(StrEnum):
    """Life cycle of a plan."""

    SCHEDULED = "scheduled"
    RUNNING = "running"
    RETRY_WAIT = "retry_wait"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    MISSED = "missed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


ACTIVE_STATES = frozenset({PlanState.SCHEDULED, PlanState.RETRY_WAIT})
FINISHED_STATES = frozenset(
    {
        PlanState.SUCCEEDED,
        PlanState.FAILED,
        PlanState.MISSED,
        PlanState.CANCELLED,
        PlanState.UNKNOWN,
    }
)


class PlanKind(StrEnum):
    """What a plan does when it is due."""

    ACTION = "action"
    """Call a Home Assistant action on entities."""

    REMINDER = "reminder"
    """Send a message to a reminder receiver."""


class PlanSource(StrEnum):
    """Where a plan came from."""

    VOICE = "voice"
    SERVICE = "service"


class AttemptResult(StrEnum):
    """Outcome of one run."""

    SUCCEEDED = "succeeded"
    SENT = "sent"
    ERROR = "error"
    CHECK_FAILED = "check_failed"


@dataclass(slots=True)
class Target:
    """One entity a plan acts on.

    ``registry_id`` is the entity registry ID, which stays the same when the
    entity ID is renamed. Entities without a unique ID have none.
    """

    entity_id: str
    registry_id: str | None = None
    name: str | None = None


@dataclass(slots=True)
class Attempt:
    """One run of a plan."""

    at: datetime
    result: AttemptResult
    error: str | None = None


@dataclass(slots=True)
class Expected:
    """What the target's state should be after the action.

    Exactly one of ``states``, ``not_states`` or ``attribute`` is used.
    """

    states: list[str] | None = None
    not_states: list[str] | None = None
    attribute: str | None = None
    value: Any = None


@dataclass(slots=True)
class Plan:
    """A planned action."""

    plan_id: str
    created_at: datetime
    created_by_user_id: str | None
    context_id: str | None
    source: PlanSource
    when_text: str
    due_utc: datetime
    action: str
    targets: list[Target]
    data: dict[str, Any]
    summary: str
    utterance: str | None = None
    language: str | None = None
    assumptions: list[str] = field(default_factory=list)
    expected: Expected | None = None
    state: PlanState = PlanState.SCHEDULED
    attempts: list[Attempt] = field(default_factory=list)
    next_attempt_utc: datetime | None = None
    calendar_event_uid: str | None = None
    finished_at: datetime | None = None
    reason: str | None = None
    """Why the plan was cancelled, failed or missed (translated when made)."""
    kind: PlanKind = PlanKind.ACTION
    message: str | None = None
    """Reminders: the text to send."""
    title: str | None = None
    """Reminders: a short title, also used as the calendar event title."""
    receiver_id: str | None = None
    """Reminders: the receiver's config subentry ID."""
    receiver_name: str | None = None
    created_by_name: str | None = None
    """Name of the person who made the plan, for the calendar and notifications."""
    calendar_entity_id: str | None = None
    """The external calendar that holds ``calendar_event_uid``."""

    @property
    def is_reminder(self) -> bool:
        """Return True for a reminder."""
        return self.kind is PlanKind.REMINDER

    @property
    def domain(self) -> str:
        """Return the action's domain."""
        return self.action.partition(".")[0]

    @property
    def service(self) -> str:
        """Return the action's service name."""
        return self.action.partition(".")[2]

    @property
    def entity_ids(self) -> list[str]:
        """Return the current entity IDs of the targets."""
        return [target.entity_id for target in self.targets]

    @property
    def is_active(self) -> bool:
        """Return True while the plan still has to run."""
        return self.state in ACTIVE_STATES

    @property
    def run_at(self) -> datetime:
        """Return when the plan runs next: the due time or the retry time."""
        if self.state is PlanState.RETRY_WAIT and self.next_attempt_utc:
            return self.next_attempt_utc
        return self.due_utc

    def as_dict(self) -> dict[str, Any]:
        """Return the plan as JSON-safe data for the store."""
        return {
            "plan_id": self.plan_id,
            "created_at": self.created_at.isoformat(),
            "created_by_user_id": self.created_by_user_id,
            "context_id": self.context_id,
            "source": self.source.value,
            "utterance": self.utterance,
            "when_text": self.when_text,
            "language": self.language,
            "assumptions": list(self.assumptions),
            "due_utc": self.due_utc.isoformat(),
            "action": self.action,
            "targets": [
                {
                    "entity_id": target.entity_id,
                    "registry_id": target.registry_id,
                    "name": target.name,
                }
                for target in self.targets
            ],
            "data": self.data,
            "expected": None
            if self.expected is None
            else {
                "states": self.expected.states,
                "not_states": self.expected.not_states,
                "attribute": self.expected.attribute,
                "value": self.expected.value,
            },
            "summary": self.summary,
            "state": self.state.value,
            "attempts": [
                {
                    "at": attempt.at.isoformat(),
                    "result": attempt.result.value,
                    "error": attempt.error,
                }
                for attempt in self.attempts
            ],
            "next_attempt_utc": _iso(self.next_attempt_utc),
            "calendar_event_uid": self.calendar_event_uid,
            "finished_at": _iso(self.finished_at),
            "reason": self.reason,
            "kind": self.kind.value,
            "message": self.message,
            "title": self.title,
            "receiver_id": self.receiver_id,
            "receiver_name": self.receiver_name,
            "created_by_name": self.created_by_name,
            "calendar_entity_id": self.calendar_entity_id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Plan:
        """Create a plan from stored data."""
        expected = data.get("expected")
        return cls(
            plan_id=data["plan_id"],
            created_at=_parse(data["created_at"]),
            created_by_user_id=data.get("created_by_user_id"),
            context_id=data.get("context_id"),
            source=PlanSource(data["source"]),
            utterance=data.get("utterance"),
            when_text=data["when_text"],
            language=data.get("language"),
            assumptions=list(data.get("assumptions", [])),
            due_utc=_parse(data["due_utc"]),
            action=data["action"],
            targets=[
                Target(
                    entity_id=target["entity_id"],
                    registry_id=target.get("registry_id"),
                    name=target.get("name"),
                )
                for target in data["targets"]
            ],
            data=dict(data.get("data") or {}),
            expected=None
            if expected is None
            else Expected(
                states=expected.get("states"),
                not_states=expected.get("not_states"),
                attribute=expected.get("attribute"),
                value=expected.get("value"),
            ),
            summary=data["summary"],
            state=PlanState(data["state"]),
            attempts=[
                Attempt(
                    at=_parse(attempt["at"]),
                    result=AttemptResult(attempt["result"]),
                    error=attempt.get("error"),
                )
                for attempt in data.get("attempts", [])
            ],
            next_attempt_utc=_parse_optional(data.get("next_attempt_utc")),
            calendar_event_uid=data.get("calendar_event_uid"),
            finished_at=_parse_optional(data.get("finished_at")),
            reason=data.get("reason"),
            kind=PlanKind(data.get("kind", PlanKind.ACTION.value)),
            message=data.get("message"),
            title=data.get("title"),
            receiver_id=data.get("receiver_id"),
            receiver_name=data.get("receiver_name"),
            created_by_name=data.get("created_by_name"),
            calendar_entity_id=data.get("calendar_entity_id"),
        )


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _parse(value: str) -> datetime:
    parsed = dt_util.parse_datetime(value)
    if parsed is None:
        raise ValueError(f"Invalid datetime in store: {value}")
    return dt_util.as_utc(parsed)


def _parse_optional(value: str | None) -> datetime | None:
    return None if value is None else _parse(value)
