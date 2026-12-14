"""The planned action and its states."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from homeassistant.util import dt as dt_util

# The due time of a person reminder without an expiry: never reached.
NO_EXPIRY = datetime(9000, 1, 1, tzinfo=UTC)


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


class TriggerEvent(StrEnum):
    """What a person does to send a person reminder."""

    ARRIVE = "arrive"
    LEAVE = "leave"


class UndoMode(StrEnum):
    """How an undo step puts back what the first step changed."""

    ON_OFF = "on_off"
    """Run the opposite action (turn_off after turn_on), if the state changed."""

    VALUE = "value"
    """Run the same action with the value read just before the first step."""


@dataclass(slots=True)
class Undo:
    """An undo step of a plan made "for N hours" (only on the undo step)."""

    parent_id: str
    duration_s: float
    mode: UndoMode
    field: str | None = None
    """VALUE: the data key to put back, like ``option``."""
    source: str | None = None
    """VALUE: where the old value is read: ``state`` or an attribute name."""
    captured: bool = False
    """The old state was read, just before the first step ran."""


@dataclass(slots=True)
class Trigger:
    """A person reminder: sent when a person arrives at or leaves a zone."""

    entity_id: str
    """The person entity."""
    event: TriggerEvent
    zone_entity_id: str
    zone_state: str
    """The person's state in that zone: ``home`` or the zone's name."""
    person_name: str
    zone_name: str
    last_state: str | None = None
    """The person's last known state, to catch changes while stopped."""
    has_expiry: bool = False
    fired_at: datetime | None = None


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
    undo: Undo | None = None
    """Set on the undo step of a plan made "for N hours"."""
    trigger: Trigger | None = None
    """Person reminders: ``due_utc`` is the expiry until the trigger fires."""

    @property
    def awaits_trigger(self) -> bool:
        """Return True for a person reminder that has not fired yet."""
        return self.trigger is not None and self.trigger.fired_at is None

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
            "undo": None
            if self.undo is None
            else {
                "parent_id": self.undo.parent_id,
                "duration_s": self.undo.duration_s,
                "mode": self.undo.mode.value,
                "field": self.undo.field,
                "source": self.undo.source,
                "captured": self.undo.captured,
            },
            "trigger": None
            if self.trigger is None
            else {
                "entity_id": self.trigger.entity_id,
                "event": self.trigger.event.value,
                "zone_entity_id": self.trigger.zone_entity_id,
                "zone_state": self.trigger.zone_state,
                "person_name": self.trigger.person_name,
                "zone_name": self.trigger.zone_name,
                "last_state": self.trigger.last_state,
                "has_expiry": self.trigger.has_expiry,
                "fired_at": _iso(self.trigger.fired_at),
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Plan:
        """Create a plan from stored data."""
        expected = data.get("expected")
        undo = data.get("undo")
        trigger = data.get("trigger")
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
            undo=None
            if undo is None
            else Undo(
                parent_id=undo["parent_id"],
                duration_s=float(undo["duration_s"]),
                mode=UndoMode(undo["mode"]),
                field=undo.get("field"),
                source=undo.get("source"),
                captured=bool(undo.get("captured", False)),
            ),
            trigger=None
            if trigger is None
            else Trigger(
                entity_id=trigger["entity_id"],
                event=TriggerEvent(trigger["event"]),
                zone_entity_id=trigger["zone_entity_id"],
                zone_state=trigger["zone_state"],
                person_name=trigger.get("person_name") or trigger["entity_id"],
                zone_name=trigger.get("zone_name") or trigger["zone_entity_id"],
                last_state=trigger.get("last_state"),
                has_expiry=bool(trigger.get("has_expiry", False)),
                fired_at=_parse_optional(trigger.get("fired_at")),
            ),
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
