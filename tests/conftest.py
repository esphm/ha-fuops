"""Shared fixtures for FUOPS tests."""

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
import pytest


@pytest.fixture(autouse=True)
async def setup_homeassistant(hass: HomeAssistant) -> None:
    """Set up the core integration, which owns entity exposure for Assist."""
    assert await async_setup_component(hass, "homeassistant", {})
