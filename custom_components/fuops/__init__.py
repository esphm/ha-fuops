"""FUOPS – Planned Actions: schedule any Home Assistant action for a future time."""

from __future__ import annotations

from dataclasses import dataclass
import logging

from awesomeversion import AwesomeVersion
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform, __version__ as ha_version
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, UnsupportedStorageVersionError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .const import (
    CALENDAR_MODE_MIRROR,
    CONF_CALENDAR_ENTITY,
    CONF_CALENDAR_MODE,
    CONF_ROUTE_DELAYED,
    DEFAULT_ROUTE_DELAYED,
    DOMAIN,
    MIN_HA_VERSION,
    NOTIFICATION_PREFIX,
)
from .manager import FuopsManager
from .mirror import CalendarMirror
from .notifier import Notifier
from .route import async_setup_routing
from .services import async_setup_services
from .store import PlanStore

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass(slots=True)
class FuopsRuntimeData:
    """Objects that live as long as the config entry is loaded."""

    manager: FuopsManager


type FuopsConfigEntry = ConfigEntry[FuopsRuntimeData]


def platforms_for(entry: ConfigEntry[FuopsRuntimeData]) -> list[Platform]:
    """Return the platforms: the own calendar only when not mirroring."""
    if entry.data.get(CONF_CALENDAR_MODE) == CALENDAR_MODE_MIRROR:
        return [Platform.SENSOR, Platform.TODO]
    return [Platform.CALENDAR, Platform.SENSOR, Platform.TODO]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the FUOPS actions, once."""
    if AwesomeVersion(ha_version) < AwesomeVersion(MIN_HA_VERSION):
        _LOGGER.error(
            "FUOPS needs Home Assistant %s or newer, this is %s",
            MIN_HA_VERSION,
            ha_version,
        )
        return False
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: FuopsConfigEntry) -> None:
    """Load plans, rebuild timers once Home Assistant has started."""
    notifier = Notifier(hass)
    await notifier.async_load()
    manager = FuopsManager(hass, entry, PlanStore(hass), notifier)
    entry.runtime_data = FuopsRuntimeData(manager)

    if entry.data.get(CONF_CALENDAR_MODE) == CALENDAR_MODE_MIRROR:
        mirror = CalendarMirror(manager, entry.data[CONF_CALENDAR_ENTITY])
        manager.calendar_sink = mirror
        mirror.start()
        registry = er.async_get(hass)
        if own := registry.async_get_entity_id(
            Platform.CALENDAR, DOMAIN, f"{entry.entry_id}_calendar"
        ):
            registry.async_remove(own)

    entry.async_on_unload(manager.async_unload)
    try:
        await manager.async_setup()
    except UnsupportedStorageVersionError as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="store_too_new"
        ) from err
    await hass.config_entries.async_forward_entry_setups(entry, platforms_for(entry))
    if entry.options.get(CONF_ROUTE_DELAYED, DEFAULT_ROUTE_DELAYED) and (
        unsub := await async_setup_routing(hass, manager)
    ):
        entry.async_on_unload(unsub)


async def async_unload_entry(hass: HomeAssistant, entry: FuopsConfigEntry) -> None:
    """Unload the platforms; timers and listeners stop through async_on_unload."""
    await hass.config_entries.async_unload_platforms_or_raise(
        entry, platforms_for(entry)
    )


async def async_remove_entry(hass: HomeAssistant, entry: FuopsConfigEntry) -> None:
    """Delete the stored plans and their notifications when FUOPS is removed."""
    store = PlanStore(hass)
    for plan_id in await store.async_load():
        persistent_notification.async_dismiss(hass, f"{NOTIFICATION_PREFIX}{plan_id}")
    await store.async_remove()
