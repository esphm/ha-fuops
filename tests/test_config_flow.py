"""Setup, reconfigure and options flows."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.fuops.config_flow import parse_delays
from custom_components.fuops.const import (
    CONF_BLOCKED_ACTIONS,
    CONF_CALENDAR_ENTITY,
    CONF_CALENDAR_MODE,
    CONF_CALENDAR_NAME,
    CONF_RETRY_DELAYS,
    DOMAIN,
)
from custom_components.fuops.manager import FuopsManager

OPTIONS = {
    "retry_count": 2,
    "retry_delays_min": "2, 10",
    "grace_minutes": 10,
    "verify_timeout_s": 20,
    "history_days": 7,
    "daytime_rule": False,
    "daytime_start": "01:00:00",
    "daytime_end": "06:59:00",
    "blocked_actions": ["lock.*", " Cover.Open_Cover "],
    "route_delayed_commands": False,
}


async def _start(hass: HomeAssistant) -> str:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["own", "mirror"]
    return str(result["flow_id"])


async def _reconfigure(hass: HomeAssistant, entry_id: str) -> Any:
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry_id}
    )


async def test_own_calendar(hass: HomeAssistant) -> None:
    flow_id = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {"next_step_id": "own"}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_CALENDAR_NAME: "  Planlagt  "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_CALENDAR_MODE: "own", CONF_CALENDAR_NAME: "Planlagt"}
    await hass.async_block_till_done()
    assert hass.states.get("calendar.fuops_planlagt") is not None


async def test_mirror_needs_a_writable_calendar(hass: HomeAssistant) -> None:
    hass.states.async_set("calendar.read_only", "off")
    flow_id = await _start(hass)
    await hass.config_entries.flow.async_configure(flow_id, {"next_step_id": "mirror"})
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_CALENDAR_ENTITY: "calendar.read_only"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_CALENDAR_ENTITY: "calendar_not_writable"}


async def test_mirror_and_reconfigure(hass: HomeAssistant, local_calendar: str) -> None:
    flow_id = await _start(hass)
    await hass.config_entries.flow.async_configure(flow_id, {"next_step_id": "mirror"})
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_CALENDAR_ENTITY: local_calendar}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert hass.states.get("calendar.fuops_planned_actions") is None

    result = await _reconfigure(hass, entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_own"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CALENDAR_NAME: "Planned actions"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data[CONF_CALENDAR_MODE] == "own"
    assert hass.states.get("calendar.fuops_planned_actions") is not None

    result = await _reconfigure(hass, entry.entry_id)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_mirror"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CALENDAR_ENTITY: "calendar.missing"}
    )
    assert result["errors"] == {CONF_CALENDAR_ENTITY: "calendar_not_writable"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CALENDAR_ENTITY: local_calendar}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data[CONF_CALENDAR_ENTITY] == local_calendar


async def test_single_instance(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_options(
    hass: HomeAssistant, entry: MockConfigEntry, manager: FuopsManager
) -> None:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    bad = OPTIONS | {
        "retry_delays_min": "0, x",
        "daytime_start": "07:00:00",
        "blocked_actions": ["no dots"],
    }
    result = await hass.config_entries.options.async_configure(result["flow_id"], bad)
    assert result["errors"] == {
        "retry_delays_min": "invalid_delays",
        "daytime_end": "invalid_window",
        "blocked_actions": "invalid_pattern",
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], OPTIONS
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_RETRY_DELAYS] == [2, 10]
    assert entry.options[CONF_BLOCKED_ACTIONS] == ["lock.*", "cover.open_cover"]
    await hass.async_block_till_done()
    settings = entry.runtime_data.manager.settings
    assert settings.retry_count == 2
    assert settings.parse_options.daytime_rule is False
    assert settings.blocked == ("lock.*", "cover.open_cover")


@pytest.mark.parametrize(
    ("text", "expected"), [("1, 5, 15", [1, 5, 15]), ("3;4", [3, 4]), ("7", [7])]
)
def test_parse_delays(text: str, expected: list[int]) -> None:
    assert parse_delays(text) == expected


@pytest.mark.parametrize("text", ["", "0", "-1", "a"])
def test_parse_delays_rejects(text: str) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        parse_delays(text)


async def test_too_old_home_assistant(hass: HomeAssistant) -> None:
    from unittest.mock import patch

    with patch("custom_components.fuops.ha_version", "2026.11.3"):
        assert not await async_setup_component(hass, DOMAIN, {})
