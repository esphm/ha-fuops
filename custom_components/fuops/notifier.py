"""Persistent notifications, one per plan, updated in place (DESIGN §11).

Every text comes from the ``common`` section of the translation files, so a new
language needs no code change.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
import logging

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.helpers import translation
from homeassistant.util import dt as dt_util

from .const import DOMAIN, NOTIFICATION_PREFIX
from .models import Plan

_LOGGER = logging.getLogger(__name__)


class NoticeKind(StrEnum):
    """Which notification to show: ``<kind>_title`` and ``<kind>_message``."""

    SUCCEEDED = "succeeded"
    RETRYING = "retrying"
    FAILED = "failed"
    MISSED = "missed"
    UNKNOWN = "unknown"
    CANCELLED = "cancelled"
    TARGET_MISSING = "target_missing"
    TIME_CHANGED = "time_changed"
    PERSON_MISSING = "person_missing"


def format_time(value: datetime) -> str:
    """Return a short local time like "Thu 24 Dec 16:00"."""
    local = dt_util.as_local(value)
    return f"{local:%a} {local.day} {local:%b %H:%M}"


class Notifier:
    """Create and update the plan notifications."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Create the notifier."""
        self.hass = hass
        self._strings: dict[str, str] = {}

    async def async_load(self) -> None:
        """Load the texts in the language of Home Assistant (English fallback)."""
        self._strings = await translation.async_get_translations(
            self.hass, self.hass.config.language, "common", [DOMAIN]
        )

    def has(self, key: str) -> bool:
        """Return True if a text exists."""
        return f"component.{DOMAIN}.common.{key}" in self._strings

    def text(self, key: str, **placeholders: str) -> str:
        """Return a translated text with its placeholders filled in."""
        template = self._strings.get(f"component.{DOMAIN}.common.{key}", key)
        try:
            return template.format(**placeholders)
        except KeyError, IndexError, ValueError:
            _LOGGER.warning("Translation %s does not match its placeholders", key)
            return template

    def trigger_text(self, plan: Plan) -> str | None:
        """Return "when Ola arrives at Home" for a person reminder, else None."""
        trigger = plan.trigger
        if trigger is None:
            return None
        text = self.text(
            f"trigger_{trigger.event}",
            person=trigger.person_name,
            zone=trigger.zone_name,
        )
        if trigger.has_expiry and trigger.fired_at is None:
            text = self.text(
                "trigger_until", trigger=text, until=format_time(plan.due_utc)
            )
        return text

    def due_text(self, plan: Plan) -> str:
        """Return when a plan is due, or the person event it waits for."""
        if plan.awaits_trigger:
            return self.trigger_text(plan) or ""
        return format_time(plan.run_at)

    async def async_plan_placeholders(self, plan: Plan) -> dict[str, str]:
        """Return the placeholders every plan notification can use."""
        by = plan.created_by_name or ""
        if (
            not by
            and plan.created_by_user_id
            and (user := await self.hass.auth.async_get_user(plan.created_by_user_id))
        ):
            by = user.name or ""
        return {
            "summary": plan.summary,
            "due": self.due_text(plan)
            if plan.awaits_trigger
            else format_time(plan.due_utc),
            "created": format_time(plan.created_at),
            "by": by or self.text("unknown_user"),
            "phrase": plan.utterance or plan.when_text,
            "plan_id": plan.plan_id,
            "reason": plan.reason or "",
            "receiver": plan.receiver_name or "",
        }

    async def async_notify(
        self, plan: Plan, kind: NoticeKind, **placeholders: str
    ) -> None:
        """Show or replace the notification of a plan."""
        values = await self.async_plan_placeholders(plan) | placeholders
        key = str(kind)
        if plan.is_reminder and self.has(f"reminder_{kind}_title"):
            key = f"reminder_{kind}"
        persistent_notification.async_create(
            self.hass,
            self.text(f"{key}_message", **values),
            title=self.text(f"{key}_title", **values),
            notification_id=f"{NOTIFICATION_PREFIX}{plan.plan_id}",
        )

    def dismiss(self, plan_id: str) -> None:
        """Remove the notification of a plan."""
        persistent_notification.async_dismiss(
            self.hass, f"{NOTIFICATION_PREFIX}{plan_id}"
        )
