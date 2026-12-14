"""Shared fixtures for FUOPS tests."""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass, field
from functools import cache
import importlib
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

from homeassistant.components import persistent_notification
from homeassistant.components.homeassistant.exposed_entities import (
    async_expose_entity,
)
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import service
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.fuops.const import (
    CALENDAR_MODE_OWN,
    CONF_CALENDAR_MODE,
    CONF_CALENDAR_NAME,
    DOMAIN,
)
from custom_components.fuops.manager import FuopsManager

EXPOSED = (
    "input_boolean.heater",
    "input_boolean.guest_light",
    "input_select.house_mode",
    "input_number.level",
    "script.noop",
    "fake.device",
)


@cache
def _importable_base_components() -> dict[str, ModuleType]:
    """Return the base components whose requirements the test image has.

    Loading the to-do component's services.yaml imports every base component
    (assist_satellite needs tts, ffmpeg, hassio, ...), which a full Home
    Assistant has but the test image does not.
    """
    modules: dict[str, ModuleType] = {}
    for name in ("calendar", "climate", "cover", "fan", "light", "notify", "todo"):
        try:
            modules[name] = importlib.import_module(f"homeassistant.components.{name}")
        except ImportError:  # pragma: no cover - depends on the image
            continue
    return modules


@pytest.fixture(autouse=True)
def base_components() -> Generator[None]:
    """Validate service files against the importable base components only."""
    with patch.object(service, "_base_components", _importable_base_components):
        yield


@pytest.fixture(autouse=True)
async def setup_homeassistant(hass: HomeAssistant) -> None:
    """Set up the core integration (entity exposure) in the Oslo time zone."""
    await hass.config.async_set_time_zone("Europe/Oslo")
    assert await async_setup_component(hass, "homeassistant", {})


@dataclass
class FakeDevice:
    """A device whose turn_on can work, be ignored, or raise."""

    mode: str = "work"
    calls: list[dict[str, Any]] = field(default_factory=list)


@pytest.fixture
async def fake(hass: HomeAssistant) -> FakeDevice:
    """Register fake.turn_on/turn_off for fake.device, with a target filter."""
    device = FakeDevice()
    hass.states.async_set("fake.device", "off", {"friendly_name": "Fake device"})

    async def turn(call: ServiceCall) -> None:
        device.calls.append(dict(call.data))
        if device.mode == "raise":
            raise HomeAssistantError("Device did not answer")
        if device.mode == "work":
            hass.states.async_set(
                "fake.device",
                "on" if call.service == "turn_on" else "off",
                {"friendly_name": "Fake device"},
            )

    for name in ("turn_on", "turn_off"):
        hass.services.async_register("fake", name, turn)
        service.async_set_service_schema(
            hass,
            "fake",
            name,
            {"description": f"fake {name}", "fields": {}, "target": {"entity": {}}},
        )

    async def lookup(call: ServiceCall) -> dict[str, Any]:
        return {}

    hass.services.async_register(
        "fake", "lookup", lookup, supports_response=SupportsResponse.ONLY
    )
    service.async_set_service_schema(
        hass, "fake", "lookup", {"fields": {}, "target": {"entity": {}}}
    )
    hass.services.async_register("fake", "untargeted", turn)
    service.async_set_service_schema(hass, "fake", "untargeted", {"fields": {}})
    return device


@pytest.fixture
async def devices(hass: HomeAssistant, fake: FakeDevice) -> None:
    """Set up helpers to plan actions on, and expose them to Assist."""
    assert await async_setup_component(
        hass,
        "input_boolean",
        {
            "input_boolean": {
                "heater": {"name": "Varmepumpe"},
                "guest_light": {"name": "Gjestelys"},
                "hidden": {"name": "Skjult"},
            }
        },
    )
    assert await async_setup_component(
        hass,
        "input_select",
        {
            "input_select": {
                "house_mode": {
                    "name": "House mode",
                    "options": ["Home", "Away", "Guest"],
                }
            }
        },
    )
    assert await async_setup_component(
        hass,
        "input_number",
        {
            "input_number": {
                "level": {"name": "Level", "min": 0, "max": 10, "step": 0.5}
            }
        },
    )
    assert await async_setup_component(
        hass, "script", {"script": {"noop": {"alias": "Noop", "sequence": []}}}
    )
    assert await async_setup_component(
        hass, "input_button", {"input_button": {"bell": {"name": "Bell"}}}
    )
    await hass.async_block_till_done()
    for entity_id in EXPOSED:
        async_expose_entity(hass, "conversation", entity_id, True)


@pytest.fixture
def notifications() -> Generator[dict[str, tuple[str, str]]]:
    """Record persistent notifications by ID as (title, message)."""
    shown: dict[str, tuple[str, str]] = {}
    real_create = persistent_notification.async_create
    real_dismiss = persistent_notification.async_dismiss

    def create(
        hass: HomeAssistant,
        message: str,
        title: str | None = None,
        notification_id: str | None = None,
    ) -> None:
        shown[notification_id or ""] = (title or "", message)
        real_create(hass, message, title, notification_id)

    def dismiss(hass: HomeAssistant, notification_id: str) -> None:
        shown.pop(notification_id, None)
        real_dismiss(hass, notification_id)

    with (
        patch.object(persistent_notification, "async_create", create),
        patch.object(persistent_notification, "async_dismiss", dismiss),
    ):
        yield shown


@pytest.fixture
def entry() -> MockConfigEntry:
    """A config entry with the own calendar."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="FUOPS",
        data={
            CONF_CALENDAR_MODE: CALENDAR_MODE_OWN,
            CONF_CALENDAR_NAME: "Planned actions",
        },
    )


@pytest.fixture
async def manager(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    devices: None,
    notifications: dict[str, tuple[str, str]],
) -> FuopsManager:
    """Set up FUOPS and return its manager."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    manager: FuopsManager = entry.runtime_data.manager
    return manager


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir: str) -> str:
    """Use a writable configuration folder (local_calendar writes a file)."""
    (Path(hass_tmp_config_dir) / ".storage").mkdir(exist_ok=True)
    return hass_tmp_config_dir


@pytest.fixture
async def local_calendar(hass: HomeAssistant) -> str:
    """Set up a local calendar that can create and delete events."""
    calendar_entry = MockConfigEntry(
        domain="local_calendar",
        data={"calendar_name": "Family", "storage_key": "family"},
    )
    calendar_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(calendar_entry.entry_id)
    await hass.async_block_till_done()
    return "calendar.family"
