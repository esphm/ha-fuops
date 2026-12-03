"""Repairs: a plan whose target entity was removed can be cancelled here."""

from __future__ import annotations

from contextlib import suppress
from typing import override

from homeassistant.components.repairs import ConfirmRepairFlow, RepairsFlow
from homeassistant.components.repairs.models import RepairsFlowResult
from homeassistant.core import HomeAssistant

from .services import get_manager
from .validator import FuopsValidationError


class CancelPlanFlow(ConfirmRepairFlow):
    """Confirm, then cancel the plan."""

    def __init__(self, plan_id: str) -> None:
        """Remember which plan the issue is about."""
        self.plan_id = plan_id

    @override
    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Cancel the plan once the user confirms."""
        if user_input is not None:
            manager = get_manager(self.hass)
            # Already finished or gone: nothing left to cancel.
            with suppress(FuopsValidationError):
                await manager.async_cancel(
                    self.plan_id,
                    manager.notifier.text("reason_repairs"),
                    notify=True,
                )
        return await super().async_step_confirm(user_input)


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create the fix flow for a FUOPS issue."""
    return CancelPlanFlow(str((data or {}).get("plan_id", "")))
