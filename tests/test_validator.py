"""Voice target resolution and the checks that have no action path."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar, entity_registry as er, intent
import pytest

from custom_components.fuops.manager import FuopsManager
from custom_components.fuops.models import Expected, Target
from custom_components.fuops.validator import (
    FuopsValidationError,
    TargetQuery,
    expected_result,
    is_blocked,
    result_matches,
    summarize,
)


async def resolve(manager: FuopsManager, action: str, query: TargetQuery) -> list[str]:
    description = await manager.validator.async_check_action(action)
    return manager.validator.resolve_voice_targets(
        action, description, query, None, "conversation"
    )


async def test_name_and_alias(
    manager: FuopsManager, entity_registry: er.EntityRegistry
) -> None:
    entity_registry.async_update_entity(
        "input_boolean.heater", aliases=[er.COMPUTED_NAME, "Varmepumpa"]
    )
    assert await resolve(
        manager, "input_boolean.turn_on", TargetQuery(name="Varmepumpe")
    ) == ["input_boolean.heater"]
    assert await resolve(
        manager, "input_boolean.turn_on", TargetQuery(name="varmepumpa")
    ) == ["input_boolean.heater"]


async def test_only_exposed_entities(manager: FuopsManager) -> None:
    with pytest.raises(FuopsValidationError) as err:
        await resolve(manager, "input_boolean.turn_on", TargetQuery(name="Skjult"))
    assert err.value.code == "target_not_found"
    with pytest.raises(FuopsValidationError) as err:
        await resolve(
            manager,
            "input_boolean.turn_on",
            TargetQuery(entity_ids=["input_boolean.hidden"]),
        )
    assert err.value.code == "entity_not_found"


async def test_exact_entity_id_when_exposed(manager: FuopsManager) -> None:
    assert await resolve(
        manager,
        "input_boolean.turn_on",
        TargetQuery(entity_ids=[" Input_Boolean.Heater "]),
    ) == ["input_boolean.heater"]


async def test_area(
    hass: HomeAssistant,
    manager: FuopsManager,
    area_registry: ar.AreaRegistry,
    entity_registry: er.EntityRegistry,
) -> None:
    area = area_registry.async_create("Stue")
    entity_registry.async_update_entity("input_boolean.heater", area_id=area.id)
    entity_registry.async_update_entity("input_boolean.guest_light", area_id=area.id)
    found = await resolve(manager, "input_boolean.turn_on", TargetQuery(area="stue"))
    assert sorted(found) == ["input_boolean.guest_light", "input_boolean.heater"]
    with pytest.raises(FuopsValidationError):
        await resolve(manager, "input_boolean.turn_on", TargetQuery(area="Kjeller"))


async def test_ambiguous_name_lists_candidates(
    hass: HomeAssistant, manager: FuopsManager, entity_registry: er.EntityRegistry
) -> None:
    entity_registry.async_update_entity("input_boolean.guest_light", name="Varmepumpe")
    with pytest.raises(FuopsValidationError) as err:
        await resolve(manager, "input_boolean.turn_on", TargetQuery(name="Varmepumpe"))
    assert err.value.code == "ambiguous_target"
    assert err.value.candidates == ["input_boolean.guest_light", "input_boolean.heater"]


async def test_no_target(manager: FuopsManager) -> None:
    with pytest.raises(FuopsValidationError) as err:
        await resolve(manager, "input_boolean.turn_on", TargetQuery())
    assert err.value.code == "no_target"


async def test_data_must_be_json(manager: FuopsManager) -> None:
    with pytest.raises(FuopsValidationError) as err:
        manager.validator.check_schema(
            "input_boolean.turn_on", ["input_boolean.heater"], {"x": object()}
        )
    assert err.value.code == "data_not_json"


async def test_unknown_user(manager: FuopsManager) -> None:
    with pytest.raises(FuopsValidationError) as err:
        await manager.validator.async_check_permissions("nobody", ["fake.device"])
    assert err.value.code == "unknown_user"


def test_is_blocked() -> None:
    assert is_blocked("lock.unlock", ["lock.*"])
    assert is_blocked(
        "alarm_control_panel.alarm_disarm", [" ALARM_CONTROL_PANEL.alarm_disarm "]
    )
    assert not is_blocked("light.turn_on", ["lock.*"])


@pytest.mark.parametrize(
    ("domain", "name", "data", "expected"),
    [
        (
            "light",
            "turn_on",
            {},
            Expected(not_states=["off", "unavailable", "unknown"]),
        ),
        ("switch", "turn_off", {}, Expected(states=["off"])),
        ("select", "select_option", {"option": "a"}, Expected(states=["a"])),
        ("climate", "set_hvac_mode", {"hvac_mode": "heat"}, Expected(states=["heat"])),
        ("number", "set_value", {"value": 3}, Expected(attribute="state", value=3)),
        ("cover", "open_cover", {}, Expected(states=["open", "opening"])),
        (
            "climate",
            "set_temperature",
            {"temperature": 21},
            Expected(attribute="temperature", value=21),
        ),
        ("climate", "set_temperature", {"temperature": 21, "hvac_mode": "heat"}, None),
        ("button", "press", {}, None),
        ("script", "turn_on", {}, None),
        ("light", "toggle", {}, None),
    ],
)
def test_expected_result(
    domain: str, name: str, data: dict[str, Any], expected: Expected | None
) -> None:
    assert expected_result(domain, name, data) == expected


@pytest.mark.parametrize(
    ("expected", "state", "ok"),
    [
        (Expected(states=["on"]), State("light.a", "on"), True),
        (Expected(not_states=["off"]), State("light.a", "off"), False),
        (Expected(attribute="state", value=3), State("number.a", "3.0"), True),
        (Expected(attribute="state", value=3), State("number.a", "abc"), False),
        (
            Expected(attribute="temperature", value=21),
            State("climate.a", "heat", {"temperature": 21.0}),
            True,
        ),
        (
            Expected(attribute="preset_mode", value="eco"),
            State("climate.a", "heat", {"preset_mode": "eco"}),
            True,
        ),
        (Expected(), State("x.a", "on"), True),
        (Expected(states=["on"]), None, False),
    ],
)
def test_result_matches(expected: Expected, state: State | None, ok: bool) -> None:
    assert result_matches(expected, state) is ok


def test_summarize() -> None:
    targets = [Target("climate.a", name="Varmepumpe")]
    assert (
        summarize({}, "climate.set_hvac_mode", targets, {"hvac_mode": "heat"})
        == "Set hvac mode: Varmepumpe (hvac_mode=heat)"
    )
    assert summarize({"name": "turn on"}, "light.turn_on", targets, {}) == (
        "Turn on: Varmepumpe"
    )


async def test_match_preferences_are_passed(manager: FuopsManager) -> None:
    description = await manager.validator.async_check_action("input_boolean.turn_on")
    found = manager.validator.resolve_voice_targets(
        "input_boolean.turn_on",
        description,
        TargetQuery(name="Varmepumpe", domains=["input_boolean"]),
        intent.MatchTargetsPreferences(),
        "conversation",
    )
    assert found == ["input_boolean.heater"]
