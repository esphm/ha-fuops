"""Plans: create, schedule, run, check, retry, cancel (DESIGN §5, §6, §10).

The store is the source of truth and is written on every state change. Timers
live in memory only and are rebuilt from the store on every start. A plan runs at
most once: ``running`` is saved before the action is called, and a plan found in
``running`` at startup becomes ``unknown`` and is never run again.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from functools import partial
import logging
from typing import TYPE_CHECKING, Any, Protocol

from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import Unauthorized, UnknownUser
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_utc_time,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util
from homeassistant.util.ulid import ulid_now

from .const import (
    ACTION_TIMEOUT,
    ALWAYS_BLOCKED_DOMAINS,
    CLEANUP_INTERVAL,
    CONF_BLOCKED_ACTIONS,
    CONF_DAYTIME_END,
    CONF_DAYTIME_RULE,
    CONF_DAYTIME_START,
    CONF_GRACE_MINUTES,
    CONF_HISTORY_DAYS,
    CONF_REMINDER_GRACE,
    CONF_RETRY_COUNT,
    CONF_RETRY_DELAYS,
    CONF_VERIFY_TIMEOUT,
    DEFAULT_BLOCKED_ACTIONS,
    DEFAULT_DAYTIME_END,
    DEFAULT_DAYTIME_START,
    DEFAULT_GRACE_MINUTES,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_REMINDER_GRACE,
    DEFAULT_RETRY_COUNT,
    DEFAULT_RETRY_DELAYS,
    DEFAULT_VERIFY_TIMEOUT,
    DOMAIN,
    EVENT_PLAN,
    ISSUE_TARGET_MISSING,
    MIN_LEAD_TIME,
    REMINDER_LATE_AFTER,
    SIGNAL_PLANS_UPDATED,
)
from .models import (
    Attempt,
    AttemptResult,
    Plan,
    PlanKind,
    PlanSource,
    PlanState,
    Trigger,
    Undo,
    UndoMode,
)
from .notifier import NoticeKind, Notifier, format_time
from .receivers import Receiver, async_deliver, get_receiver
from .store import PlanStore
from .timeparse import ParseOptions
from .triggers import fires, is_valid
from .validator import (
    ActionValidator,
    CheckedAction,
    FuopsValidationError,
    UndoStep,
    expected_result,
    is_blocked,
    read_old_value,
    restore_summary,
    result_matches,
    same_value,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

_LOGGER = logging.getLogger(__name__)


class CalendarSink(Protocol):
    """Where plans are shown as calendar events, besides the own calendar."""

    async def async_add(self, plan: Plan) -> str | None:
        """Create the event; return its UID."""

    async def async_update(self, plan: Plan) -> None:
        """Update the event title after the plan finished."""

    async def async_remove(self, plan: Plan) -> None:
        """Delete the event."""

    @property
    def entity_id(self) -> str:
        """Return the calendar the events are written to."""


@dataclass(frozen=True, slots=True)
class Settings:
    """Options, with defaults filled in."""

    retry_count: int
    retry_delays: tuple[int, ...]
    grace: timedelta
    reminder_grace: timedelta
    verify_timeout: float
    history: timedelta
    blocked: tuple[str, ...]
    parse_options: ParseOptions

    @classmethod
    def from_options(cls, options: Mapping[str, Any]) -> Settings:
        """Read the options flow values."""
        return cls(
            retry_count=int(options.get(CONF_RETRY_COUNT, DEFAULT_RETRY_COUNT)),
            retry_delays=tuple(
                int(delay)
                for delay in options.get(CONF_RETRY_DELAYS, DEFAULT_RETRY_DELAYS)
            )
            or DEFAULT_RETRY_DELAYS,
            grace=timedelta(
                minutes=float(options.get(CONF_GRACE_MINUTES, DEFAULT_GRACE_MINUTES))
            ),
            reminder_grace=timedelta(
                minutes=float(options.get(CONF_REMINDER_GRACE, DEFAULT_REMINDER_GRACE))
            ),
            verify_timeout=float(
                options.get(CONF_VERIFY_TIMEOUT, DEFAULT_VERIFY_TIMEOUT)
            ),
            history=timedelta(
                days=float(options.get(CONF_HISTORY_DAYS, DEFAULT_HISTORY_DAYS))
            ),
            blocked=tuple(options.get(CONF_BLOCKED_ACTIONS, DEFAULT_BLOCKED_ACTIONS)),
            parse_options=ParseOptions(
                daytime_rule=bool(options.get(CONF_DAYTIME_RULE, True)),
                daytime_start=time.fromisoformat(
                    options.get(CONF_DAYTIME_START, DEFAULT_DAYTIME_START)
                ),
                daytime_end=time.fromisoformat(
                    options.get(CONF_DAYTIME_END, DEFAULT_DAYTIME_END)
                ),
            ),
        )

    def retry_delay(self, failed_attempts: int) -> timedelta:
        """Return the wait before the next attempt."""
        index = min(failed_attempts - 1, len(self.retry_delays) - 1)
        return timedelta(minutes=self.retry_delays[index])


@dataclass(slots=True)
class NewPlan:
    """Everything needed to create a plan, besides the checked action."""

    due: datetime
    when_text: str
    source: PlanSource
    context: Context | None
    utterance: str | None = None
    language: str | None = None
    assumptions: tuple[str, ...] = ()
    created_by_name: str | None = None
    immediate: bool = False
    """Run now: "for N hours" without a start time."""


async def async_wait_for_result(
    hass: HomeAssistant, entity_id: str, plan: Plan, wait_seconds: float
) -> bool:
    """Wait until the entity shows the expected result, or the timeout ends."""
    expected = plan.expected
    if expected is None or result_matches(expected, hass.states.get(entity_id)):
        return True
    done: asyncio.Future[bool] = hass.loop.create_future()

    @callback
    def _changed(event: Event[EventStateChangedData]) -> None:
        if not done.done() and result_matches(expected, event.data["new_state"]):
            done.set_result(True)

    @callback
    def _timeout(_now: datetime) -> None:
        if not done.done():
            done.set_result(result_matches(expected, hass.states.get(entity_id)))

    unsub_state = async_track_state_change_event(hass, [entity_id], _changed)
    unsub_timer = async_call_later(hass, wait_seconds, _timeout)
    try:
        return await done
    finally:
        unsub_state()
        unsub_timer()


class FuopsManager:
    """Owns all plans of the config entry."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry[Any],
        store: PlanStore,
        notifier: Notifier,
    ) -> None:
        """Create the manager; call async_setup next."""
        self.hass = hass
        self.entry = entry
        self.store = store
        self.notifier = notifier
        self.settings = Settings.from_options(entry.options)
        self.validator = ActionValidator(hass, self.settings.blocked)
        self.plans: dict[str, Plan] = {}
        self.calendar_sink: CalendarSink | None = None
        self.started = False
        self._timers: dict[str, CALLBACK_TYPE] = {}
        self._unsubs: list[Callable[[], None]] = []
        self._tasks: set[asyncio.Task[None]] = set()
        self._lock = asyncio.Lock()
        self._tracked: set[str] = set()
        self._unsub_tracking: CALLBACK_TYPE | None = None

    # --- life cycle ---

    async def async_setup(self) -> None:
        """Load plans and wait for Home Assistant to finish starting."""
        self.plans = await self.store.async_load()
        self._unsubs.append(
            self.hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED, self._async_registry_updated
            )
        )
        self._unsubs.append(async_at_started(self.hass, self._async_started))

    async def _async_started(self, _hass: HomeAssistant) -> None:
        """Run nothing before Home Assistant has started (DESIGN §6)."""
        await self.async_start()

    async def async_start(self, now: datetime | None = None) -> None:
        """Rebuild timers, and handle plans that were due while stopped."""
        now = now or dt_util.utcnow()
        started_at = format_time(now)
        changed: list[tuple[Plan, NoticeKind, dict[str, str]]] = []
        for plan in list(self.plans.values()):
            if plan.state is PlanState.RUNNING:
                self._finish(plan, PlanState.UNKNOWN, now)
                changed.append((plan, NoticeKind.UNKNOWN, {}))
            elif plan.is_active and plan.trigger is not None and plan.awaits_trigger:
                self._start_trigger(plan, plan.trigger, now, changed)
            elif plan.is_active:
                if plan.run_at > now:
                    self._schedule(plan)
                elif now - plan.run_at <= self.grace_for(plan):
                    self._start_run(plan.plan_id)
                else:
                    plan.reason = self.notifier.text(
                        "reason_not_running", at=format_time(plan.run_at)
                    )
                    self._finish(plan, PlanState.MISSED, now)
                    changed.append(
                        (
                            plan,
                            NoticeKind.MISSED,
                            {"at": format_time(plan.run_at), "started": started_at},
                        )
                    )
        self.started = True
        self._cleanup(now)
        await self._async_move_calendar_events()
        await self._async_save()
        for plan, kind, extra in changed:
            await self.notifier.async_notify(plan, kind, **extra)
            self._fire_event(plan)
            await self._async_calendar_update(plan)
        for plan, _kind, _extra in changed:
            await self._async_settle_undo(plan)
        self._check_all_targets()
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._async_periodic_cleanup, CLEANUP_INTERVAL
            )
        )
        self._signal()

    def _start_trigger(
        self,
        plan: Plan,
        trigger: Trigger,
        now: datetime,
        changed: list[tuple[Plan, NoticeKind, dict[str, str]]],
    ) -> None:
        """Catch a person change made while stopped, or expire, or wait."""
        state = self.hass.states.get(trigger.entity_id)
        current = state.state if state else None
        if fires(trigger, trigger.last_state, current):
            self._fire_trigger(plan, trigger, current, now)
        elif trigger.has_expiry and plan.due_utc <= now:
            plan.reason = self.notifier.text(
                "reason_trigger_expired", until=format_time(plan.due_utc)
            )
            self._finish(plan, PlanState.CANCELLED, now)
            changed.append((plan, NoticeKind.CANCELLED, {}))
        else:
            if is_valid(current):
                trigger.last_state = current
            self._schedule(plan)

    def grace_for(self, plan: Plan) -> timedelta:
        """Return how late a plan may still run after a restart.

        An undo step always runs: putting things back is still right later.
        """
        if plan.undo is not None:
            return timedelta.max
        return self.settings.reminder_grace if plan.is_reminder else self.settings.grace

    async def _async_move_calendar_events(self) -> None:
        """Re-add active plans whose event is in another (older) calendar.

        A changed calendar choice must never look like deleted events. Events in
        the old calendar are left there.
        """
        sink = self.calendar_sink
        for plan in self.active_plans():
            if plan.awaits_trigger:
                continue
            if plan.calendar_event_uid is None and sink is None:
                continue
            if sink is not None and plan.calendar_entity_id == sink.entity_id:
                continue
            if (
                sink is not None
                and plan.calendar_entity_id is None
                and (plan.calendar_event_uid is not None)
            ):
                # Saved by v0.2.0, which did not record the calendar: it is this one.
                plan.calendar_entity_id = sink.entity_id
                continue
            plan.calendar_event_uid = None
            plan.calendar_entity_id = None
            if sink is not None:
                try:
                    plan.calendar_event_uid = await sink.async_add(plan)
                    plan.calendar_entity_id = sink.entity_id
                except Exception:
                    _LOGGER.exception(
                        "Could not add plan %s to the calendar", plan.plan_id
                    )

    async def async_unload(self) -> None:
        """Cancel every timer, listener and running task."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._unsub_tracking is not None:
            self._unsub_tracking()
            self._unsub_tracking = None
        self._tracked = set()
        for cancel in self._timers.values():
            cancel()
        self._timers.clear()
        if self._tasks:
            # A reload (for example after changing options) must not cut a run
            # short: that would leave the plan "running" and later "unknown".
            _done, pending = await asyncio.wait(
                self._tasks, timeout=ACTION_TIMEOUT + self.settings.verify_timeout
            )
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        self._tasks.clear()

    # --- queries ---

    def active_plans(self) -> list[Plan]:
        """Return plans that still have to run, soonest first."""
        return sorted(
            (plan for plan in self.plans.values() if plan.is_active),
            key=lambda plan: plan.run_at,
        )

    def plans_for(
        self, entity_ids: list[str], exclude: str | None = None
    ) -> list[Plan]:
        """Return active plans that act on any of the entities."""
        wanted = set(entity_ids)
        return [
            plan
            for plan in self.active_plans()
            if plan.plan_id != exclude and wanted & set(plan.entity_ids)
        ]

    def undo_steps(self, plan_id: str) -> list[Plan]:
        """Return the undo steps of a plan made "for N hours"."""
        return [
            plan
            for plan in self.plans.values()
            if plan.undo is not None and plan.undo.parent_id == plan_id
        ]

    def get(self, plan_id: str) -> Plan:
        """Return a plan or raise."""
        if (plan := self.plans.get(plan_id)) is None:
            raise FuopsValidationError(
                "plan_not_found", f"No plan with ID {plan_id}", plan_id=plan_id
            )
        return plan

    # --- create, cancel, run now ---

    def _check_due(self, new: NewPlan) -> datetime:
        if new.immediate:
            return dt_util.utcnow()
        return self._check_time(new.due)

    @staticmethod
    def _check_time(value: datetime) -> datetime:
        due = dt_util.as_utc(value)
        if due < dt_util.utcnow() + MIN_LEAD_TIME:
            raise FuopsValidationError(
                "too_soon",
                "The time must be at least 30 seconds from now",
                due=format_time(due),
            )
        return due

    @staticmethod
    def _same_minute(first: datetime, second: datetime) -> bool:
        return first.replace(second=0, microsecond=0) == second.replace(
            second=0, microsecond=0
        )

    def _new_plan(self, new: NewPlan, due: datetime, **fields: Any) -> Plan:
        context = new.context
        return Plan(
            plan_id=ulid_now(),
            created_at=dt_util.utcnow(),
            created_by_user_id=context.user_id if context else None,
            context_id=context.id if context else None,
            source=new.source,
            utterance=new.utterance,
            when_text=new.when_text,
            language=new.language,
            assumptions=list(new.assumptions),
            due_utc=due,
            created_by_name=new.created_by_name,
            **fields,
        )

    async def async_create(
        self,
        checked: CheckedAction,
        new: NewPlan,
        undo_steps: list[UndoStep] | None = None,
        duration: timedelta | None = None,
    ) -> Plan:
        """Save a checked action plan, and its undo steps, and schedule them."""
        due = self._check_due(new)
        for plan in self.active_plans():
            if plan.undo is None and (
                plan.action == checked.action
                and sorted(plan.entity_ids)
                == sorted(t.entity_id for t in checked.targets)
                and plan.data == checked.data
                and self._same_minute(plan.due_utc, due)
            ):
                raise FuopsValidationError(
                    "duplicate",
                    f"The same action is already planned for {format_time(due)} "
                    f"(plan {plan.plan_id})",
                    plan_id=plan.plan_id,
                    due=format_time(due),
                )
        plan = self._new_plan(
            new,
            due,
            action=checked.action,
            targets=checked.targets,
            data=checked.data,
            expected=checked.expected,
            summary=checked.summary,
        )
        steps: list[Plan] = []
        if undo_steps and duration is not None:
            for step in undo_steps:
                undo_plan = self._new_plan(
                    new,
                    due + duration,
                    action=step.action,
                    targets=[step.target],
                    data={},
                    expected=step.expected,
                    summary=step.summary,
                    undo=Undo(
                        parent_id=plan.plan_id,
                        duration_s=duration.total_seconds(),
                        mode=step.mode,
                        field=step.field,
                        source=step.source,
                    ),
                )
                steps.append(undo_plan)
        await self._async_add_all([plan, *steps], checked.warnings)
        return plan

    async def async_create_reminder(
        self,
        receiver: Receiver,
        title: str,
        message: str,
        new: NewPlan,
        warnings: list[str],
        *,
        trigger: Trigger | None = None,
    ) -> Plan:
        """Save a reminder and schedule it.

        A person reminder (``trigger``) has no time: ``new.due`` is its expiry.
        """
        if trigger is not None:
            due = self._check_time(new.due) if trigger.has_expiry else new.due
        else:
            due = self._check_due(new)
        for plan in self.active_plans():
            if (
                plan.is_reminder
                and plan.receiver_id == receiver.receiver_id
                and plan.message == message
                and (
                    self._same_trigger(plan.trigger, trigger)
                    if trigger is not None or plan.awaits_trigger
                    else self._same_minute(plan.due_utc, due)
                )
            ):
                raise FuopsValidationError(
                    "duplicate",
                    f"The same reminder is already planned for {format_time(due)} "
                    f"(plan {plan.plan_id})",
                    plan_id=plan.plan_id,
                    due=format_time(due),
                )
        plan = self._new_plan(
            new,
            due,
            action="",
            targets=[],
            data={},
            summary=title,
            kind=PlanKind.REMINDER,
            title=title,
            message=message,
            receiver_id=receiver.receiver_id,
            receiver_name=receiver.name,
            trigger=trigger,
        )
        await self._async_add_all([plan], warnings)
        return plan

    @staticmethod
    def _same_trigger(first: Trigger | None, second: Trigger | None) -> bool:
        if first is None or second is None or first.fired_at is not None:
            return False
        return (first.entity_id, first.event, first.zone_entity_id) == (
            second.entity_id,
            second.event,
            second.zone_entity_id,
        )

    async def _async_add_all(self, plans: list[Plan], warnings: list[str]) -> None:
        """Save all plans before any of them can run, then schedule them."""
        for plan in plans:
            self.plans[plan.plan_id] = plan
        await self._async_save()
        now = dt_util.utcnow()
        start_now = [
            plan for plan in plans if not plan.awaits_trigger and plan.run_at <= now
        ]
        for plan in plans:
            if plan not in start_now:
                self._schedule(plan)
        if self.calendar_sink is not None:
            for plan in plans:
                if plan.awaits_trigger:
                    continue
                try:
                    plan.calendar_event_uid = await self.calendar_sink.async_add(plan)
                    plan.calendar_entity_id = self.calendar_sink.entity_id
                except Exception:
                    _LOGGER.exception(
                        "Could not add plan %s to the calendar", plan.plan_id
                    )
                    warnings.append(
                        "The plan is saved, but it could not be added to the calendar"
                    )
            await self._async_save()
        for plan in plans:
            self._fire_event(plan)
        self._signal()
        for plan in start_now:
            self._start_run(plan.plan_id)

    async def async_reschedule(
        self, plan_id: str, due: datetime, when_text: str
    ) -> Plan:
        """Move an active plan to a new time."""
        plan = self._get_active(plan_id)
        if plan.awaits_trigger or plan.undo is not None or self.undo_steps(plan_id):
            raise FuopsValidationError(
                "cannot_move",
                "This plan has no time of its own and cannot be moved",
                plan_id=plan_id,
            )
        plan.due_utc = self._check_time(due)
        plan.when_text = when_text
        plan.state = PlanState.SCHEDULED
        plan.next_attempt_utc = None
        self._schedule(plan)
        await self._async_save()
        self.notifier.dismiss(plan_id)
        await self._async_move_event(plan)
        self._fire_event(plan)
        self._signal()
        return plan

    async def async_update_reminder(
        self, plan_id: str, title: str, message: str, receiver: Receiver
    ) -> Plan:
        """Change the text or the receiver of an active reminder."""
        plan = self._get_active(plan_id)
        if not plan.is_reminder:
            raise FuopsValidationError(
                "not_a_reminder", f"Plan {plan_id} is not a reminder", plan_id=plan_id
            )
        plan.title = plan.summary = title
        plan.message = message
        plan.receiver_id = receiver.receiver_id
        plan.receiver_name = receiver.name
        await self._async_save()
        ir.async_delete_issue(
            self.hass, DOMAIN, f"{ISSUE_TARGET_MISSING}_{plan.plan_id}"
        )
        await self._async_calendar_update(plan)
        self._signal()
        return plan

    def _get_active(self, plan_id: str) -> Plan:
        plan = self.get(plan_id)
        if not plan.is_active:
            raise FuopsValidationError(
                "plan_not_active",
                f"Plan {plan_id} is {plan.state.value}",
                plan_id=plan_id,
                state=plan.state.value,
            )
        return plan

    async def _async_move_event(self, plan: Plan) -> None:
        """Put a moved plan's event in the mirrored calendar at its new time."""
        sink = self.calendar_sink
        if sink is None or plan.calendar_entity_id not in (None, sink.entity_id):
            return
        try:
            if plan.calendar_event_uid is not None:
                await sink.async_remove(plan)
            plan.calendar_event_uid = await sink.async_add(plan)
            plan.calendar_entity_id = sink.entity_id
        except Exception:
            _LOGGER.exception("Could not move plan %s in the calendar", plan.plan_id)
        await self._async_save()

    async def async_cancel(
        self,
        plan_id: str,
        reason: str,
        *,
        notify: bool = False,
        from_calendar: bool = False,
    ) -> Plan:
        """Cancel an active plan.

        ``notify`` shows a notification (for cancels the user did not ask for in
        a conversation, like a deleted calendar event or a Repairs fix).
        ``from_calendar`` means the calendar event is already gone.
        """
        plan = self.get(plan_id)
        if not plan.is_active:
            raise FuopsValidationError(
                "plan_not_active",
                f"Plan {plan_id} is {plan.state.value} and cannot be cancelled",
                plan_id=plan_id,
                state=plan.state.value,
            )
        self._cancel_timer(plan_id)
        plan.reason = reason
        self._finish(plan, PlanState.CANCELLED, dt_util.utcnow())
        await self._async_save()
        if notify:
            await self.notifier.async_notify(plan, NoticeKind.CANCELLED)
        else:
            self.notifier.dismiss(plan_id)
        self._fire_event(plan)
        if from_calendar:
            plan.calendar_event_uid = None
            await self._async_save()
        else:
            await self._async_calendar_update(plan, removed=True)
        await self._async_settle_undo(plan)
        self._signal()
        return plan

    async def async_delete(self, plan_id: str) -> None:
        """Remove a finished plan from the history."""
        plan = self.get(plan_id)
        if plan.is_active or plan.state is PlanState.RUNNING:
            raise FuopsValidationError(
                "plan_not_active",
                f"Plan {plan_id} is {plan.state.value}",
                plan_id=plan_id,
                state=plan.state.value,
            )
        del self.plans[plan_id]
        await self._async_save()
        self._signal()

    async def async_run_now(self, plan_id: str) -> Plan:
        """Run an active plan right away (for testing)."""
        plan = self.get(plan_id)
        if not plan.is_active:
            raise FuopsValidationError(
                "plan_not_active",
                f"Plan {plan_id} is {plan.state.value}",
                plan_id=plan_id,
                state=plan.state.value,
            )
        self._cancel_timer(plan_id)
        if plan.trigger is not None and plan.awaits_trigger:
            self._fire_trigger(plan, plan.trigger, None, dt_util.utcnow())
        else:
            await self._start_run(plan_id)
        return plan

    # --- running ---

    def _schedule(self, plan: Plan) -> None:
        self._cancel_timer(plan.plan_id)
        if (
            plan.trigger is not None
            and plan.awaits_trigger
            and not plan.trigger.has_expiry
        ):
            return  # Waits for the person only.
        self._timers[plan.plan_id] = async_track_point_in_utc_time(
            self.hass, partial(self._fire, plan.plan_id), plan.run_at
        )

    def _cancel_timer(self, plan_id: str) -> None:
        if (cancel := self._timers.pop(plan_id, None)) is not None:
            cancel()

    @callback
    def _fire(self, plan_id: str, _now: datetime) -> None:
        self._timers.pop(plan_id, None)
        self._start_run(plan_id)

    def _start_run(self, plan_id: str) -> asyncio.Task[None]:
        task = self.entry.async_create_background_task(
            self.hass, self._async_run(plan_id), f"{DOMAIN} run {plan_id}"
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _async_run(self, plan_id: str) -> None:
        """Run a plan once, check the result and plan a retry if needed."""
        waiting = self.plans.get(plan_id)
        if waiting is not None and waiting.is_active:
            if waiting.awaits_trigger:
                # The expiry of a person reminder that was never triggered.
                await self.async_cancel(
                    plan_id,
                    self.notifier.text(
                        "reason_trigger_expired", until=format_time(waiting.due_utc)
                    ),
                    notify=True,
                )
                return
            if self._waits_for_first_step(waiting):
                return
        async with self._lock:
            plan = self.plans.get(plan_id)
            if plan is None or not plan.is_active:
                return
            plan.state = PlanState.RUNNING
            plan.next_attempt_utc = None
            await self._async_save()
            self._signal()

        started = dt_util.utcnow()
        try:
            result, error, retry = await self._async_attempt(plan)
        except Exception as err:
            _LOGGER.exception("Unexpected error while running plan %s", plan_id)
            result, error, retry = (
                AttemptResult.ERROR,
                self.notifier.text("error_unexpected", error=str(err) or repr(err)),
                False,
            )
        plan.attempts.append(Attempt(at=started, result=result, error=error))

        if result in (AttemptResult.SUCCEEDED, AttemptResult.SENT):
            self._finish(plan, PlanState.SUCCEEDED, dt_util.utcnow())
            await self._async_save()
            if plan.is_reminder:
                # The reminder itself is the notification; clear any retry notice.
                self.notifier.dismiss(plan.plan_id)
            else:
                await self.notifier.async_notify(
                    plan, NoticeKind.SUCCEEDED, at=format_time(started)
                )
        elif retry and len(plan.attempts) <= self.settings.retry_count:
            next_at = dt_util.utcnow() + self.settings.retry_delay(len(plan.attempts))
            plan.state = PlanState.RETRY_WAIT
            plan.next_attempt_utc = next_at
            plan.reason = error
            self._schedule(plan)
            await self._async_save()
            if self._was_cancelled(plan):
                return  # Cancelled while saving; the cancel already notified.
            await self.notifier.async_notify(
                plan,
                NoticeKind.RETRYING,
                attempt=str(len(plan.attempts)),
                attempts=str(self.settings.retry_count + 1),
                at=format_time(started),
                error=error or "",
                next=format_time(next_at),
            )
        else:
            plan.reason = error
            self._finish(plan, PlanState.FAILED, dt_util.utcnow())
            await self._async_save()
            await self.notifier.async_notify(
                plan,
                NoticeKind.FAILED,
                error=error or "",
                history=", ".join(
                    f"{format_time(attempt.at)} ({attempt.error or attempt.result})"
                    for attempt in plan.attempts
                ),
            )
        self._fire_event(plan)
        await self._async_calendar_update(plan)
        await self._async_settle_undo(plan)
        self._signal()

    async def _async_attempt(
        self, plan: Plan
    ) -> tuple[AttemptResult, str | None, bool]:
        """Call the action once. Return (result, error, worth retrying)."""
        if plan.is_reminder:
            return await self._async_deliver(plan)
        missing = self._missing_targets(plan)
        if missing:
            return (
                AttemptResult.ERROR,
                self.notifier.text("error_entity_gone", entities=", ".join(missing)),
                False,
            )
        if plan.domain in ALWAYS_BLOCKED_DOMAINS or is_blocked(
            plan.action, self.settings.blocked
        ):
            return (
                AttemptResult.ERROR,
                self.notifier.text("error_blocked", action=plan.action),
                False,
            )
        try:
            self.validator.check_schema(plan.action, plan.entity_ids, plan.data)
        except FuopsValidationError as err:
            return AttemptResult.ERROR, err.message, False
        if plan.undo is not None and not plan.undo.captured:
            return (
                AttemptResult.ERROR,
                self.notifier.text("error_nothing_read"),
                False,
            )
        await self._async_read_old_state(plan)

        context = Context(user_id=plan.created_by_user_id, parent_id=plan.context_id)
        try:
            async with asyncio.timeout(ACTION_TIMEOUT):
                await self.hass.services.async_call(
                    plan.domain,
                    plan.service,
                    {**plan.data, ATTR_ENTITY_ID: plan.entity_ids},
                    blocking=True,
                    context=context,
                )
        except TimeoutError:
            return AttemptResult.ERROR, self.notifier.text("error_timeout"), True
        except (Unauthorized, UnknownUser) as err:
            # Retrying cannot fix a missing user or a missing permission.
            return AttemptResult.ERROR, str(err) or type(err).__name__, False
        except Exception as err:  # noqa: BLE001 - any action error is recorded
            return AttemptResult.ERROR, str(err) or type(err).__name__, True

        if plan.expected is None:
            return AttemptResult.SENT, None, False
        results = await asyncio.gather(
            *(
                async_wait_for_result(
                    self.hass, entity_id, plan, self.settings.verify_timeout
                )
                for entity_id in plan.entity_ids
            )
        )
        failed = [
            entity_id
            for entity_id, ok in zip(plan.entity_ids, results, strict=True)
            if not ok
        ]
        if failed:
            states = ", ".join(
                f"{entity_id} is {self._state_text(entity_id)}" for entity_id in failed
            )
            return (
                AttemptResult.CHECK_FAILED,
                self.notifier.text("error_not_confirmed", states=states),
                True,
            )
        return AttemptResult.SUCCEEDED, None, False

    async def _async_deliver(
        self, plan: Plan
    ) -> tuple[AttemptResult, str | None, bool]:
        """Send a reminder once. Sent is success; an error is retried."""
        receiver = get_receiver(self.entry, plan.receiver_id, plan.receiver_name)
        if receiver is None:
            return (
                AttemptResult.ERROR,
                self.notifier.text(
                    "error_receiver_gone", receiver=plan.receiver_name or "?"
                ),
                False,
            )
        message = plan.message or plan.summary
        if not plan.attempts and dt_util.utcnow() - plan.due_utc > REMINDER_LATE_AFTER:
            message = self.notifier.text(
                "reminder_delayed", message=message, due=format_time(plan.due_utc)
            )
        context = Context(user_id=plan.created_by_user_id, parent_id=plan.context_id)
        try:
            async with asyncio.timeout(ACTION_TIMEOUT):
                await async_deliver(
                    self.hass,
                    receiver,
                    title=plan.title or plan.summary,
                    message=message,
                    plan_id=plan.plan_id,
                    due=dt_util.as_local(plan.due_utc),
                    context=context,
                )
        except TimeoutError:
            # A slow script has started; sending again could repeat the reminder.
            return AttemptResult.SENT, None, False
        except (Unauthorized, UnknownUser) as err:
            return AttemptResult.ERROR, str(err) or type(err).__name__, False
        except Exception as err:  # noqa: BLE001 - any delivery error is recorded
            return AttemptResult.ERROR, str(err) or type(err).__name__, True
        return AttemptResult.SENT, None, False

    @staticmethod
    def _was_cancelled(plan: Plan) -> bool:
        """Return True if the plan stopped being active (read after an await)."""
        return not plan.is_active

    def _state_text(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        return state.state if state else "missing"

    def _finish(self, plan: Plan, state: PlanState, now: datetime) -> None:
        plan.state = state
        plan.finished_at = now
        plan.next_attempt_utc = None
        ir.async_delete_issue(
            self.hass, DOMAIN, f"{ISSUE_TARGET_MISSING}_{plan.plan_id}"
        )

    # --- "for N hours": undo steps ---

    def _waits_for_first_step(self, plan: Plan) -> bool:
        """Return True if an undo step must wait for (or skip) its first step.

        It runs after the first step succeeded, or ended unknown after the old
        state was read. Otherwise the first step decides (and cancels it).
        """
        if plan.undo is None or (parent := self.plans.get(plan.undo.parent_id)) is None:
            return False
        return parent.state not in (PlanState.SUCCEEDED, PlanState.UNKNOWN)

    async def _async_read_old_state(self, parent: Plan) -> None:
        """Read what each undo step will put back, just before the first step."""
        changed = False
        for step in self.undo_steps(parent.plan_id):
            undo = step.undo
            if undo is None or not step.is_active or undo.captured:
                continue
            target = step.targets[0]
            name = target.name or target.entity_id
            state = self.hass.states.get(target.entity_id)
            if undo.mode is UndoMode.ON_OFF:
                if parent.expected is not None and result_matches(
                    parent.expected, state
                ):
                    await self.async_cancel(
                        step.plan_id,
                        self.notifier.text("reason_nothing_to_undo", entity=name),
                    )
                    continue
            else:
                value = read_old_value(step.domain, undo.source or "state", state)
                if value is None:
                    await self.async_cancel(
                        step.plan_id,
                        self.notifier.text("reason_undo_unreadable", entity=name),
                        notify=True,
                    )
                    continue
                if undo.field in parent.data and same_value(
                    value, parent.data[undo.field]
                ):
                    await self.async_cancel(
                        step.plan_id,
                        self.notifier.text("reason_nothing_to_undo", entity=name),
                    )
                    continue
                step.data = {str(undo.field): value}
                try:
                    self.validator.check_schema(step.action, step.entity_ids, step.data)
                except FuopsValidationError as err:
                    await self.async_cancel(step.plan_id, err.message, notify=True)
                    continue
                step.expected = expected_result(step.domain, step.service, step.data)
                step.summary = restore_summary(target, undo.field, value)
            undo.captured = True
            changed = True
        if changed:
            await self._async_save()
            self._signal()

    async def _async_settle_undo(self, parent: Plan) -> None:
        """After the first step: time the undo steps, or cancel them."""
        steps = [step for step in self.undo_steps(parent.plan_id) if step.is_active]
        if not steps or parent.is_active or parent.state is PlanState.RUNNING:
            return
        if parent.state is PlanState.SUCCEEDED:
            done = parent.finished_at or dt_util.utcnow()
            for step in steps:
                if step.undo is None:
                    continue
                due = done + timedelta(seconds=step.undo.duration_s)
                moved = abs(due - step.due_utc) >= timedelta(minutes=1)
                step.due_utc = due
                self._schedule(step)
                if moved:
                    await self._async_move_event(step)
            await self._async_save()
            return
        for step in steps:
            if (
                parent.state is PlanState.UNKNOWN
                and step.undo is not None
                and step.undo.captured
            ):
                self._schedule(step)  # Put back what may have changed.
                continue
            await self.async_cancel(
                step.plan_id,
                self.notifier.text("reason_first_step", summary=parent.summary),
            )

    # --- person reminders ---

    def _fire_trigger(
        self, plan: Plan, trigger: Trigger, state: str | None, now: datetime
    ) -> None:
        """Send a person reminder now."""
        trigger.fired_at = now
        if is_valid(state):
            trigger.last_state = state
        plan.due_utc = now
        self._cancel_timer(plan.plan_id)
        self._start_run(plan.plan_id)

    @callback
    def _update_tracking(self) -> None:
        """Follow the people that active person reminders wait for."""
        wanted = {
            plan.trigger.entity_id
            for plan in self.plans.values()
            if plan.is_active and plan.trigger is not None and plan.awaits_trigger
        }
        if wanted == self._tracked:
            return
        if self._unsub_tracking is not None:
            self._unsub_tracking()
            self._unsub_tracking = None
        self._tracked = wanted
        if wanted:
            self._unsub_tracking = async_track_state_change_event(
                self.hass, sorted(wanted), self._async_person_changed
            )

    @callback
    def _async_person_changed(self, event: Event[EventStateChangedData]) -> None:
        new_state = event.data["new_state"]
        new = new_state.state if new_state else None
        changed = False
        for plan in list(self.plans.values()):
            trigger = plan.trigger
            if (
                trigger is None
                or not plan.is_active
                or not plan.awaits_trigger
                or trigger.entity_id != event.data["entity_id"]
            ):
                continue
            if fires(trigger, trigger.last_state, new):
                self._fire_trigger(plan, trigger, new, dt_util.utcnow())
            elif is_valid(new) and new != trigger.last_state:
                trigger.last_state = new
                changed = True
        if changed:
            self.entry.async_create_task(self.hass, self._async_save())

    # --- targets: renames and removals ---

    def _missing_targets(self, plan: Plan) -> list[str]:
        """Follow renames and re-added entities; return entities that are gone.

        Changes to a target are saved in the background.
        """
        registry = er.async_get(self.hass)
        missing: list[str] = []
        changed = False
        for target in plan.targets:
            entry = (
                registry.async_get(target.registry_id) if target.registry_id else None
            )
            if entry is None:
                # Removed and added back with the same entity ID: a new registry ID.
                entry = registry.async_get(target.entity_id)
                if entry is not None:
                    target.registry_id = entry.id
                    changed = True
            if entry is not None:
                if target.entity_id != entry.entity_id:
                    target.entity_id = entry.entity_id
                    changed = True
            elif target.registry_id or self.hass.states.get(target.entity_id) is None:
                missing.append(target.entity_id)
        if changed:
            self.entry.async_create_task(self.hass, self._async_save())
        return missing

    @callback
    def _async_registry_updated(
        self, event: Event[er.EventEntityRegistryUpdatedData]
    ) -> None:
        data = event.data
        if data["action"] == "update" and "old_entity_id" in data:
            old, new = data["old_entity_id"], data["entity_id"]
            renamed = False
            for plan in self.plans.values():
                for target in plan.targets:
                    if target.entity_id == old:
                        target.entity_id = new
                        renamed = True
                if plan.trigger is not None and plan.trigger.entity_id == old:
                    plan.trigger.entity_id = new
                    renamed = True
            if renamed:
                self.entry.async_create_task(self.hass, self._async_save())
                self._signal()
        elif data["action"] == "create":
            # An entity added back: its plans work again.
            for plan in self.plans_for([data["entity_id"]]):
                if not self._missing_targets(plan):
                    ir.async_delete_issue(
                        self.hass, DOMAIN, f"{ISSUE_TARGET_MISSING}_{plan.plan_id}"
                    )
        elif data["action"] == "remove":
            for plan in self.plans_for([data["entity_id"]]):
                self._report_missing(plan, data["entity_id"])

    def _check_all_targets(self) -> None:
        for plan in self.active_plans():
            if (
                plan.trigger is not None
                and plan.awaits_trigger
                and self.hass.states.get(plan.trigger.entity_id) is None
            ):
                self._report_missing(plan, plan.trigger.entity_id, person=True)
            elif plan.is_reminder:
                if (
                    get_receiver(self.entry, plan.receiver_id, plan.receiver_name)
                    is None
                ):
                    self._report_missing(plan, plan.receiver_name or "?")
            elif missing := self._missing_targets(plan):
                self._report_missing(plan, ", ".join(missing))

    def _report_missing(self, plan: Plan, entity: str, *, person: bool = False) -> None:
        """Raise a Repairs issue and a notification right away."""
        key = ISSUE_TARGET_MISSING
        if person:
            key = "person_missing"
        elif plan.is_reminder:
            key = "receiver_missing"
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{ISSUE_TARGET_MISSING}_{plan.plan_id}",
            config_entry_id=self.entry.entry_id,
            data={"plan_id": plan.plan_id},
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=key,
            translation_placeholders={
                "summary": plan.summary,
                "entity": entity,
                "due": self.notifier.due_text(plan),
            },
        )
        self.entry.async_create_task(
            self.hass,
            self.notifier.async_notify(
                plan,
                NoticeKind.PERSON_MISSING if person else NoticeKind.TARGET_MISSING,
                entity=entity,
            ),
        )

    # --- calendar, events, cleanup ---

    async def _async_calendar_update(
        self, plan: Plan, *, removed: bool = False
    ) -> None:
        if (
            self.calendar_sink is None
            or plan.calendar_event_uid is None
            or plan.calendar_entity_id != self.calendar_sink.entity_id
        ):
            return
        try:
            if removed:
                await self.calendar_sink.async_remove(plan)
                plan.calendar_event_uid = None
                await self._async_save()
            else:
                await self.calendar_sink.async_update(plan)
        except Exception:
            _LOGGER.exception("Could not update the calendar for plan %s", plan.plan_id)

    def _fire_event(self, plan: Plan) -> None:
        """Fire an event for the logbook and for automations."""
        self.hass.bus.async_fire(
            EVENT_PLAN,
            {
                "plan_id": plan.plan_id,
                "kind": plan.kind.value,
                "state": plan.state.value,
                "action": plan.action,
                "entity_id": plan.entity_ids[0] if plan.entity_ids else None,
                "entity_ids": plan.entity_ids,
                "summary": plan.summary,
                "due": None if plan.awaits_trigger else plan.due_utc.isoformat(),
                "reason": plan.reason,
                "receiver": plan.receiver_name,
            },
            context=Context(user_id=plan.created_by_user_id, parent_id=plan.context_id),
        )

    def _cleanup(self, now: datetime) -> bool:
        """Drop finished plans older than the history setting."""
        old = [
            plan_id
            for plan_id, plan in self.plans.items()
            if plan.finished_at is not None
            and now - plan.finished_at > self.settings.history
        ]
        for plan_id in old:
            del self.plans[plan_id]
            self.notifier.dismiss(plan_id)
        return bool(old)

    async def _async_periodic_cleanup(self, now: datetime) -> None:
        if self._cleanup(now):
            await self._async_save()
            self._signal()

    async def _async_save(self) -> None:
        await self.store.async_save(self.plans)

    def _signal(self) -> None:
        if self.started:
            self._update_tracking()
        async_dispatcher_send(
            self.hass, f"{SIGNAL_PLANS_UPDATED}_{self.entry.entry_id}"
        )
