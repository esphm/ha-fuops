"""The FUOPS calendar: plans as events; deleting an event cancels the plan."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from homeassistant.components.calendar import (
    CalendarEntity,
    CalendarEntityFeature,
    CalendarEvent,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CALENDAR_NAME,
    DEFAULT_CALENDAR_NAME,
    DOMAIN,
    EVENT_DURATION,
)
from .entity import FuopsEntity
from .models import Plan, PlanState
from .notifier import Notifier
from .validator import FuopsValidationError

if TYPE_CHECKING:
    from . import FuopsConfigEntry

PARALLEL_UPDATES = 0

PREFIX_KEYS = {
    PlanState.SUCCEEDED: "event_prefix_succeeded",
    PlanState.FAILED: "event_prefix_failed",
    PlanState.MISSED: "event_prefix_missed",
    PlanState.UNKNOWN: "event_prefix_unknown",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FuopsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the FUOPS calendar."""
    async_add_entities([PlannedActionsCalendar(entry)])


def event_title(notifier: Notifier, plan: Plan) -> str:
    """Return the event title, with a result prefix once the plan has finished."""
    title = plan.summary
    if plan.is_reminder:
        title = f"{notifier.text('event_prefix_reminder')} {title}"
    if key := PREFIX_KEYS.get(plan.state):
        return f"{notifier.text(key)} {title}"
    return title


def event_description(notifier: Notifier, plan: Plan) -> str:
    """Return the event description with everything about the plan."""
    by = plan.created_by_name or notifier.text("unknown_user")
    if plan.is_reminder:
        return notifier.text(
            "event_description_reminder",
            plan_id=plan.plan_id,
            message=plan.message or "",
            receiver=plan.receiver_name or "",
            by=by,
            phrase=plan.utterance or plan.when_text,
            state=plan.state.value,
        )
    return notifier.text(
        "event_description",
        plan_id=plan.plan_id,
        action=plan.action,
        targets=", ".join(plan.entity_ids),
        data=", ".join(f"{key}={value}" for key, value in plan.data.items()) or "-",
        by=by,
        phrase=plan.utterance or plan.when_text,
        state=plan.state.value,
    )


def plan_event(notifier: Notifier, plan: Plan) -> CalendarEvent:
    """Return a 15-minute calendar event for a plan."""
    start = dt_util.as_local(plan.due_utc)
    return CalendarEvent(
        start=start,
        end=start + EVENT_DURATION,
        summary=event_title(notifier, plan),
        description=event_description(notifier, plan),
        uid=plan.plan_id,
    )


class PlannedActionsCalendar(FuopsEntity, CalendarEntity):
    """Read-only calendar of plans, where deleting an event cancels the plan."""

    _attr_supported_features = CalendarEntityFeature.DELETE_EVENT

    def __init__(self, entry: FuopsConfigEntry) -> None:
        """Create the calendar with the name chosen in the setup."""
        super().__init__(entry, "calendar")
        name = entry.data.get(CONF_CALENDAR_NAME) or DEFAULT_CALENDAR_NAME
        if name == DEFAULT_CALENDAR_NAME:
            self._attr_translation_key = "planned_actions"
        else:
            self._attr_name = name

    def _shown(self) -> list[Plan]:
        return sorted(
            (
                plan
                for plan in self.manager.plans.values()
                if plan.state is not PlanState.CANCELLED and not plan.awaits_trigger
            ),
            key=lambda plan: plan.due_utc,
        )

    @property
    def event(self) -> CalendarEvent | None:
        """Return the next active plan."""
        plans = [p for p in self.manager.active_plans() if not p.awaits_trigger]
        return plan_event(self.manager.notifier, plans[0]) if plans else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Return the plans in a time range."""
        return [
            plan_event(self.manager.notifier, plan)
            for plan in self._shown()
            if start_date <= plan.due_utc + EVENT_DURATION and plan.due_utc <= end_date
        ]

    async def async_delete_event(
        self,
        uid: str,
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        """Cancel the plan, or remove a finished one from the history."""
        try:
            plan = self.manager.get(uid)
            if plan.is_active:
                await self.manager.async_cancel(
                    uid,
                    self.manager.notifier.text("reason_calendar_deleted"),
                    notify=True,
                    from_calendar=True,
                )
            else:
                await self.manager.async_delete(uid)
        except FuopsValidationError as err:
            raise ServiceValidationError(
                err.message,
                translation_domain=DOMAIN,
                translation_key=err.code,
                translation_placeholders=err.placeholders or None,
            ) from None
