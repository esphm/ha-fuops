"""Base entity: one service device, updates when plans change."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_PLANS_UPDATED

if TYPE_CHECKING:
    from . import FuopsConfigEntry
    from .manager import FuopsManager


class FuopsEntity(Entity):
    """An entity that shows FUOPS plans."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: FuopsConfigEntry, key: str) -> None:
        """Set up the entity for the config entry."""
        self.entry = entry
        self.manager: FuopsManager = entry.runtime_data.manager
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="FUOPS",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Update whenever plans change."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_PLANS_UPDATED}_{self.entry.entry_id}",
                self._async_plans_updated,
            )
        )

    @callback
    def _async_plans_updated(self) -> None:
        """Write the new state."""
        self.async_write_ha_state()
