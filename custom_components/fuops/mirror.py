"""Mirror plans into a calendar the user already has (DESIGN §12).

One way: FUOPS creates, renames and deletes events. Deleting the event in that
calendar cancels the plan, but only when the calendar is available, the fetch
worked, and the event is still missing in a check at least 4 minutes after it was
first missed (two checks, 5 minutes apart). A changed event time is
not applied (the plan keeps its time); the user gets a notification instead.
"""

from __future__ import annotations

from contextlib import suppress
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING

from homeassistant.components.calendar import (
    CalendarEntity,
    CalendarEntityFeature,
    CalendarEvent,
)
from homeassistant.components.calendar.const import DATA_COMPONENT
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .calendar import event_description, event_title
from .const import EVENT_DURATION, MIRROR_CHECK_INTERVAL, MIRROR_CONFIRM_AFTER
from .models import Plan
from .notifier import NoticeKind, format_time
from .validator import FuopsValidationError

if TYPE_CHECKING:
    from .manager import FuopsManager

_LOGGER = logging.getLogger(__name__)

WRITABLE = CalendarEntityFeature.CREATE_EVENT | CalendarEntityFeature.DELETE_EVENT
# How far an event may be moved and still be found (moving never changes the plan).
FETCH_WINDOW = timedelta(days=7)


def calendar_entity(hass: HomeAssistant, entity_id: str) -> CalendarEntity | None:
    """Return the calendar entity object, or None if it is not loaded."""
    component = hass.data.get(DATA_COMPONENT)
    return component.get_entity(entity_id) if component else None


def is_writable(entity: CalendarEntity | None) -> bool:
    """Return True if FUOPS can create and delete events in the calendar."""
    if entity is None:
        return False
    features = entity.supported_features or 0
    return features & WRITABLE == WRITABLE


class CalendarMirror:
    """Keep plans in an existing calendar in step with FUOPS."""

    def __init__(self, manager: FuopsManager, entity_id: str) -> None:
        """Mirror into ``entity_id``."""
        self.manager = manager
        self.hass = manager.hass
        self.entity_id = entity_id
        self._missing_since: dict[str, datetime] = {}
        self._time_warned: set[str] = set()

    def _entity(self) -> CalendarEntity:
        entity = calendar_entity(self.hass, self.entity_id)
        if not is_writable(entity) or entity is None:
            raise HomeAssistantError(
                f"{self.entity_id} is not loaded or cannot create and delete events"
            )
        return entity

    def start(self) -> None:
        """Check the calendar every 5 minutes."""
        self.manager.entry.async_on_unload(
            async_track_time_interval(
                self.hass, self._async_check, MIRROR_CHECK_INTERVAL
            )
        )

    async def _fetch(self, entity: CalendarEntity, plan: Plan) -> list[CalendarEvent]:
        start = dt_util.as_local(plan.due_utc)
        return await entity.async_get_events(
            self.hass, start - FETCH_WINDOW, start + FETCH_WINDOW
        )

    async def async_add(self, plan: Plan) -> str | None:
        """Create the event and find its UID by the plan ID in the description."""
        entity = self._entity()
        start = dt_util.as_local(plan.due_utc)
        await entity.async_create_event(
            dtstart=start,
            dtend=start + EVENT_DURATION,
            summary=event_title(self.manager.notifier, plan),
            description=event_description(self.manager.notifier, plan),
        )
        for event in await self._fetch(entity, plan):
            if event.uid and plan.plan_id in (event.description or ""):
                return event.uid
        _LOGGER.warning(
            "Created an event for plan %s in %s but could not find its UID",
            plan.plan_id,
            self.entity_id,
        )
        return None

    async def async_update(self, plan: Plan) -> None:
        """Show the result in the title, if the calendar can edit events."""
        entity = self._entity()
        if not plan.calendar_event_uid or not (
            (entity.supported_features or 0) & CalendarEntityFeature.UPDATE_EVENT
        ):
            return
        start = dt_util.as_local(plan.due_utc)
        await entity.async_update_event(
            plan.calendar_event_uid,
            {
                "dtstart": start,
                "dtend": start + EVENT_DURATION,
                "summary": event_title(self.manager.notifier, plan),
                "description": event_description(self.manager.notifier, plan),
            },
        )

    async def async_remove(self, plan: Plan) -> None:
        """Delete the event of a cancelled plan."""
        if plan.calendar_event_uid:
            await self._entity().async_delete_event(plan.calendar_event_uid)

    async def _async_check(self, _now: datetime | None = None) -> None:
        """Cancel plans whose event was deleted; warn about moved events."""
        state = self.hass.states.get(self.entity_id)
        entity = calendar_entity(self.hass, self.entity_id)
        if entity is None or state is None or state.state == STATE_UNAVAILABLE:
            return
        active = self.manager.active_plans()
        uids = {plan.calendar_event_uid for plan in active}
        for stale in [uid for uid in self._missing_since if uid not in uids]:
            self._missing_since.pop(stale)
        self._time_warned &= {uid for uid in uids if uid is not None}
        for plan in active:
            if plan.calendar_event_uid is None or (
                plan.calendar_entity_id != self.entity_id
            ):
                continue
            uid = plan.calendar_event_uid
            try:
                events = await self._fetch(entity, plan)
            except Exception:
                _LOGGER.debug("Could not read %s", self.entity_id, exc_info=True)
                continue
            event = next((event for event in events if event.uid == uid), None)
            if event is None:
                # Cancel only when a later check, at least one interval minus a
                # minute after the first, still misses the event.
                first = self._missing_since.setdefault(uid, dt_util.utcnow())
                if dt_util.utcnow() - first >= MIRROR_CONFIRM_AFTER:
                    self._missing_since.pop(uid, None)
                    if not plan.is_active:
                        continue  # Started running during this check.
                    with suppress(FuopsValidationError):
                        await self.manager.async_cancel(
                            plan.plan_id,
                            self.manager.notifier.text("reason_calendar_deleted"),
                            notify=True,
                            from_calendar=True,
                        )
                continue
            self._missing_since.pop(uid, None)
            start = event.start
            if (
                isinstance(start, datetime)
                and abs(start - plan.due_utc) >= timedelta(minutes=1)
                and uid not in self._time_warned
            ):
                self._time_warned.add(uid)
                await self.manager.notifier.async_notify(
                    plan, NoticeKind.TIME_CHANGED, moved_to=format_time(start)
                )
