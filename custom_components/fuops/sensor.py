"""Sensors: number of active plans, and when the next one runs."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import MAX_SENSOR_PLANS
from .entity import FuopsEntity
from .models import Plan
from .planner import plan_summary

if TYPE_CHECKING:
    from . import FuopsConfigEntry

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FuopsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    async_add_entities([ActivePlansSensor(entry), NextPlanSensor(entry)])


class ActivePlansSensor(FuopsEntity, SensorEntity):
    """How many plans are waiting to run."""

    _attr_translation_key = "active_plans"
    _unrecorded_attributes = frozenset({"plans"})

    def __init__(self, entry: FuopsConfigEntry) -> None:
        """Create the sensor."""
        super().__init__(entry, "active_plans")

    @property
    def native_value(self) -> int:
        """Return the number of active plans."""
        return len(self.manager.active_plans())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the next plans, at most 20."""
        return {
            "plans": [
                plan_summary(plan, self.manager)
                for plan in self.manager.active_plans()[:MAX_SENSOR_PLANS]
            ]
        }


class NextPlanSensor(FuopsEntity, SensorEntity):
    """When the next plan runs."""

    _attr_translation_key = "next_plan"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, entry: FuopsConfigEntry) -> None:
        """Create the sensor."""
        super().__init__(entry, "next_plan")

    def _timed(self) -> list[Plan]:
        return [plan for plan in self.manager.active_plans() if not plan.awaits_trigger]

    @property
    def native_value(self) -> datetime | None:
        """Return when the next plan runs (person reminders have no time)."""
        plans = self._timed()
        return plans[0].run_at if plans else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the next plan's summary and ID."""
        plans = self._timed()
        if not plans:
            return {"summary": None, "plan_id": None}
        return {"summary": plans[0].summary, "plan_id": plans[0].plan_id}
