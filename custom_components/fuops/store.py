"""The plan store: the single source of truth, written on every change."""

from __future__ import annotations

import logging
from typing import Any, override

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import STORAGE_KEY, STORAGE_MINOR_VERSION, STORAGE_VERSION
from .models import Plan

_LOGGER = logging.getLogger(__name__)


class _VersionedStore(Store[dict[str, Any]]):
    """Store with migrations between FUOPS storage versions."""

    @override
    async def _async_migrate_func(
        self,
        old_major_version: int,
        old_minor_version: int,
        old_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Migrate stored plans to the current version.

        Add a step here, with a test, whenever the stored format changes. A store
        from a newer major version is refused by Home Assistant before this runs.
        """
        if old_major_version == 1 and old_minor_version < 2:
            # 1.2 adds reminders: every older plan is an action.
            for plan in old_data.get("plans", []):
                plan.setdefault("kind", "action")
        # 1.3 adds the optional "undo" and "trigger" fields: nothing to change.
        return old_data


class PlanStore:
    """Load and save plans."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Create the store."""
        self._store = _VersionedStore(
            hass,
            STORAGE_VERSION,
            STORAGE_KEY,
            minor_version=STORAGE_MINOR_VERSION,
            atomic_writes=True,
        )

    async def async_load(self) -> dict[str, Plan]:
        """Load all plans. A plan that cannot be read is logged and skipped."""
        data = await self._store.async_load()
        plans: dict[str, Plan] = {}
        for raw in (data or {}).get("plans", []):
            try:
                plan = Plan.from_dict(raw)
            except KeyError, ValueError:
                _LOGGER.exception("Skipping a stored plan that cannot be read: %s", raw)
                continue
            plans[plan.plan_id] = plan
        return plans

    async def async_save(self, plans: dict[str, Plan]) -> None:
        """Write all plans now. Not delayed: a plan state must never be lost."""
        await self._store.async_save(
            {"plans": [plan.as_dict() for plan in plans.values()]}
        )

    async def async_remove(self) -> None:
        """Delete the store file, when the integration is removed."""
        await self._store.async_remove()
