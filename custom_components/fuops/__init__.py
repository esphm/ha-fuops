"""FUOPS – Planned Actions: schedule any Home Assistant action for a future time."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass(slots=True)
class FuopsRuntimeData:
    """Objects that live as long as the config entry is loaded."""


type FuopsConfigEntry = ConfigEntry[FuopsRuntimeData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up FUOPS. Services are registered here, once, in a later step."""
    return True


async def async_setup_entry(hass: HomeAssistant, entry: FuopsConfigEntry) -> None:
    """Set up FUOPS from a config entry."""
    entry.runtime_data = FuopsRuntimeData()


async def async_unload_entry(hass: HomeAssistant, entry: FuopsConfigEntry) -> None:
    """Unload a config entry."""
