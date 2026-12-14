"""The reminders to-do list: add, edit, move and cancel reminders in the UI.

Each reminder is an item. Active reminders need action; sent, failed and missed
ones are completed. Adding an item with a due time plans a reminder ("Kari: …"
sends it to the receiver Kari). Ticking off or deleting an active item cancels
the reminder; changing its time moves it.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .entity import FuopsEntity
from .models import Plan, PlanKind, PlanSource, PlanState
from .planner import RemindRequest, async_remind
from .receivers import Receiver, receivers, resolve_receiver
from .services import async_check_plan_access
from .validator import FuopsValidationError

if TYPE_CHECKING:
    from . import FuopsConfigEntry

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FuopsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the reminders to-do list."""
    async_add_entities([RemindersTodoList(entry)])


def _error(err: FuopsValidationError) -> ServiceValidationError:
    return ServiceValidationError(
        err.message,
        translation_domain=DOMAIN,
        translation_key=err.code,
        translation_placeholders=err.placeholders or None,
    )


def split_receiver(
    configured: list[Receiver], summary: str
) -> tuple[Receiver | None, str]:
    """Split "Kari: Buy milk" into the receiver Kari and "Buy milk"."""
    name, colon, rest = summary.partition(":")
    if colon and rest.strip():
        for receiver in configured:
            if receiver.name.casefold() == name.strip().casefold():
                return receiver, rest.strip()
    return None, summary.strip()


def _check_reopen(item: TodoItem) -> None:
    """Refuse to make a sent or ended reminder active again."""
    if item.status == TodoItemStatus.NEEDS_ACTION:
        raise FuopsValidationError(
            "todo_finished", "This reminder has already been sent or has ended"
        )


class RemindersTodoList(FuopsEntity, TodoListEntity):
    """The FUOPS reminders as a to-do list."""

    _attr_translation_key = "reminders"
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
        | TodoListEntityFeature.SET_DUE_DATETIME_ON_ITEM
        | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    )

    def __init__(self, entry: FuopsConfigEntry) -> None:
        """Create the list."""
        super().__init__(entry, "reminders")
        self._attr_todo_items = self._items()

    @callback
    def _async_plans_updated(self) -> None:
        self._attr_todo_items = self._items()
        self.async_write_ha_state()

    def _default(self) -> Receiver | None:
        return next((r for r in receivers(self.entry) if r.default), None)

    def _items(self) -> list[TodoItem]:
        reminders = [
            plan
            for plan in self.manager.plans.values()
            if plan.kind is PlanKind.REMINDER and plan.state is not PlanState.CANCELLED
        ]
        active = sorted(
            (plan for plan in reminders if plan.is_active),
            key=lambda plan: plan.run_at,
        )
        finished = sorted(
            (plan for plan in reminders if not plan.is_active),
            key=lambda plan: plan.finished_at or plan.due_utc,
            reverse=True,
        )
        default = self._default()
        return [self._item(plan, default) for plan in (*active, *finished)]

    def _item(self, plan: Plan, default: Receiver | None) -> TodoItem:
        notifier = self.manager.notifier
        summary = plan.title or plan.summary
        if plan.receiver_name and (
            default is None or plan.receiver_id != default.receiver_id
        ):
            summary = f"{plan.receiver_name}: {summary}"
        lines = []
        if plan.message and plan.message != (plan.title or plan.summary):
            lines.append(plan.message)
        if plan.trigger is not None:
            lines.append(notifier.trigger_text(plan) or "")
        if plan.state in (PlanState.FAILED, PlanState.MISSED, PlanState.UNKNOWN):
            lines.append(
                notifier.text(f"todo_{plan.state.value}", reason=plan.reason or "")
            )
        return TodoItem(
            summary=summary,
            uid=plan.plan_id,
            status=TodoItemStatus.NEEDS_ACTION
            if plan.is_active or plan.state is PlanState.RUNNING
            else TodoItemStatus.COMPLETED,
            due=None if plan.awaits_trigger else dt_util.as_local(plan.due_utc),
            description="\n".join(lines) or None,
            completed=plan.finished_at,
        )

    @staticmethod
    def _due(due: date | datetime | None) -> datetime:
        if not isinstance(due, datetime):
            raise _error(
                FuopsValidationError(
                    "todo_needs_time", "Give the reminder a date and a time"
                )
            )
        return due

    def _user_id(self) -> str | None:
        return self._context.user_id if self._context else None

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Plan a reminder for the item's due time."""
        due = self._due(item.due)
        receiver, title = split_receiver(receivers(self.entry), item.summary or "")
        request = RemindRequest(
            when=None,
            due=due,
            message=(item.description or "").strip() or title,
            title=title,
            receiver=receiver.name if receiver else None,
            source=PlanSource.SERVICE,
            context=self._context,
            language=self.hass.config.language,
        )
        try:
            await async_remind(self.manager, request)
        except FuopsValidationError as err:
            raise _error(err) from None

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Cancel a ticked-off reminder, or change its text or time."""
        manager = self.manager
        try:
            plan = manager.get(str(item.uid))
            await async_check_plan_access(
                self.hass, manager, self._user_id(), plan.plan_id
            )
            if not plan.is_active:
                _check_reopen(item)
                return
            if item.status == TodoItemStatus.COMPLETED:
                await manager.async_cancel(
                    plan.plan_id, manager.notifier.text("reason_todo_done")
                )
                return
            await self._async_edit(plan, item)
        except FuopsValidationError as err:
            raise _error(err) from None

    async def _async_edit(self, plan: Plan, item: TodoItem) -> None:
        manager = self.manager
        configured = receivers(self.entry)
        receiver, title = split_receiver(configured, item.summary or "")
        if receiver is None:
            current = next(
                (r for r in configured if r.receiver_id == plan.receiver_id), None
            )
            receiver = current or resolve_receiver(
                self.entry, None, self._user_id(), None
            )
        old_title = plan.title or plan.summary
        # The description shows the message (when it differs from the title),
        # then the person event: drop the line FUOPS added.
        trigger_line = manager.notifier.trigger_text(plan)
        lines = [
            line.strip()
            for line in (item.description or "").split("\n")
            if line.strip() and line.strip() != trigger_line
        ]
        message = lines[0] if lines else title
        if (title, message, receiver.receiver_id) != (
            old_title,
            plan.message,
            plan.receiver_id,
        ):
            await manager.async_update_reminder(plan.plan_id, title, message, receiver)
        if plan.awaits_trigger:
            if item.due is not None:
                raise FuopsValidationError(
                    "cannot_move",
                    "A person reminder has no time and cannot be moved",
                    plan_id=plan.plan_id,
                )
            return
        due = self._due(item.due)
        if abs((dt_util.as_utc(due) - plan.due_utc).total_seconds()) >= 60:
            await manager.async_reschedule(
                plan.plan_id, due, dt_util.as_local(due).isoformat()
            )

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Cancel active reminders; remove finished ones from the history."""
        manager = self.manager
        try:
            for uid in uids:
                plan = manager.get(uid)
                await async_check_plan_access(
                    self.hass, manager, self._user_id(), plan.plan_id
                )
                if plan.is_active:
                    await manager.async_cancel(
                        uid, manager.notifier.text("reason_todo_deleted")
                    )
                else:
                    await manager.async_delete(uid)
        except FuopsValidationError as err:
            raise _error(err) from None
