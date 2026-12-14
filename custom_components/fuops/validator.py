"""Check a requested action before it is accepted (DESIGN §7).

Nothing here keeps a fixed list of allowed actions. Any entity-targeted action is
checked with Home Assistant's own action schema and description, and with the
target entity's current capabilities. A request that would fail is rejected with
a ``FuopsValidationError`` and never saved.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
import json
import math
import re
from typing import Any

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components.homeassistant import async_should_expose
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_FRIENDLY_NAME,
    ATTR_SUPPORTED_FEATURES,
    STATE_OFF,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, State, SupportsResponse
from homeassistant.helpers import entity_registry as er, intent, service
import probatio

from .const import ALWAYS_BLOCKED_DOMAINS, SENT_ONLY_DOMAINS
from .models import Expected, Target, UndoMode

ACTION_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")

# Keys that would widen the target past the checked entities if put in `data`.
TARGET_KEYS = frozenset(
    {
        "area_id",
        "device_id",
        "entity_id",
        "exclude",
        "floor_id",
        "label_id",
        "target",
    }
)

# Field → state attribute that lists the allowed values.
OPTION_FIELDS = {
    "hvac_mode": "hvac_modes",
    "preset_mode": "preset_modes",
    "fan_mode": "fan_modes",
    "swing_mode": "swing_modes",
    "swing_horizontal_mode": "swing_horizontal_modes",
    "option": "options",
    "effect": "effect_list",
    "source": "source_list",
    "sound_mode": "sound_mode_list",
    "operation_mode": "operation_list",
    "mode": "available_modes",
}
# Field → (minimum attribute, maximum attribute).
RANGE_FIELDS = {
    "temperature": ("min_temp", "max_temp"),
    "target_temp_low": ("min_temp", "max_temp"),
    "target_temp_high": ("min_temp", "max_temp"),
    "humidity": ("min_humidity", "max_humidity"),
    "value": ("min", "max"),
    "color_temp_kelvin": ("min_color_temp_kelvin", "max_color_temp_kelvin"),
}
FIXED_RANGES = {
    "brightness_pct": (0, 100),
    "position": (0, 100),
    "tilt_position": (0, 100),
    "percentage": (0, 100),
    "volume_level": (0, 1),
}
# Single-value actions whose result can be read back from an attribute.
ATTRIBUTE_RESULTS = {
    "set_temperature": ("temperature", "temperature"),
    "set_preset_mode": ("preset_mode", "preset_mode"),
    "set_fan_mode": ("fan_mode", "fan_mode"),
    "set_swing_mode": ("swing_mode", "swing_mode"),
    "set_percentage": ("percentage", "percentage"),
    "set_humidity": ("humidity", "humidity"),
    "volume_set": ("volume_level", "volume_level"),
}
STATE_RESULTS = {
    "open_cover": ["open", "opening"],
    "close_cover": ["closed", "closing"],
    "open_valve": ["open", "opening"],
    "close_valve": ["closed", "closing"],
}
NOT_ON = [STATE_OFF, STATE_UNAVAILABLE, STATE_UNKNOWN]
# "For N hours": actions with an opposite action.
OPPOSITES = {
    "turn_on": "turn_off",
    "turn_off": "turn_on",
    "open_cover": "close_cover",
    "close_cover": "open_cover",
    "open_valve": "close_valve",
    "close_valve": "open_valve",
}
# "For N hours": actions whose old value is read back and set again:
# action → (data key, where the old value is: "state" or an attribute).
RESTORABLE = {
    "select_option": ("option", "state"),
    "set_hvac_mode": ("hvac_mode", "state"),
    "set_value": ("value", "state"),
    **{
        name: (field, attribute)
        for name, (field, attribute) in ATTRIBUTE_RESULTS.items()
    },
}
NUMERIC_VALUE_DOMAINS = frozenset({"input_number", "number"})


class FuopsValidationError(Exception):
    """A request that FUOPS does not accept.

    ``code`` is a stable translation key; ``message`` is English, for the voice
    tool result and the log.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        candidates: list[str] | None = None,
        **placeholders: str,
    ) -> None:
        """Store the code, message and placeholders."""
        super().__init__(message)
        self.code = code
        self.message = message
        self.placeholders = placeholders
        self.candidates = candidates or []


@dataclass(slots=True)
class TargetQuery:
    """How the voice tool names its target."""

    entity_ids: list[str] = field(default_factory=list)
    name: str | None = None
    area: str | None = None
    floor: str | None = None
    domains: list[str] = field(default_factory=list)
    device_classes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class UndoStep:
    """The undo step for one target of a plan made "for N hours"."""

    target: Target
    action: str
    expected: Expected | None
    summary: str
    mode: UndoMode
    field: str | None = None
    source: str | None = None


@dataclass(slots=True)
class CheckedAction:
    """An action that passed every check."""

    action: str
    targets: list[Target]
    data: dict[str, Any]
    expected: Expected | None
    summary: str
    warnings: list[str]


def split_action(action: str) -> tuple[str, str]:
    """Return (domain, service) or raise."""
    action = action.strip().lower()
    if not ACTION_RE.match(action):
        raise FuopsValidationError(
            "invalid_action",
            f"'{action}' is not an action; use the form domain.action, "
            "like light.turn_on",
            action=action,
        )
    domain, _, name = action.partition(".")
    return domain, name


def is_blocked(action: str, patterns: Iterable[str]) -> bool:
    """Return True if a blocked-actions pattern matches the action."""
    return any(fnmatchcase(action, pattern.strip().lower()) for pattern in patterns)


class ActionValidator:
    """Run the checks of DESIGN §7."""

    def __init__(self, hass: HomeAssistant, blocked: Iterable[str]) -> None:
        """Create a validator with the configured blocked-actions patterns."""
        self.hass = hass
        self.blocked = list(blocked)

    async def async_description(self, domain: str, name: str) -> dict[str, Any]:
        """Return the action description, with its target filter and fields."""
        descriptions = await service.async_get_all_descriptions(self.hass)
        description: dict[str, Any] = descriptions.get(domain, {}).get(name) or {}
        return description

    async def async_check_action(self, action: str) -> dict[str, Any]:
        """Check that the action exists, is allowed and targets entities."""
        domain, name = split_action(action)
        action = f"{domain}.{name}"
        if domain in ALWAYS_BLOCKED_DOMAINS or is_blocked(action, self.blocked):
            raise FuopsValidationError(
                "action_blocked",
                f"{action} is blocked and cannot be planned",
                action=action,
            )
        if not self.hass.services.has_service(domain, name):
            raise FuopsValidationError(
                "action_not_found", f"The action {action} does not exist", action=action
            )
        if self.hass.services.supports_response(domain, name) is SupportsResponse.ONLY:
            raise FuopsValidationError(
                "action_returns_data",
                f"{action} only returns data, so there is nothing to plan",
                action=action,
            )
        description = await self.async_description(domain, name)
        if not _entity_filters(description):
            raise FuopsValidationError(
                "action_without_target",
                f"{action} does not act on entities, so it cannot be planned",
                action=action,
            )
        return description

    def resolve_voice_targets(
        self,
        action: str,
        description: dict[str, Any],
        query: TargetQuery,
        preferences: intent.MatchTargetsPreferences | None,
        assistant: str,
    ) -> list[str]:
        """Resolve the voice tool's target to exposed entity IDs only."""
        entity_ids: list[str] = []
        for raw_id in query.entity_ids:
            entity_id = raw_id.strip().lower()
            if self.hass.states.get(entity_id) is None or not async_should_expose(
                self.hass, assistant, entity_id
            ):
                raise FuopsValidationError(
                    "entity_not_found",
                    f"No entity {entity_id} is exposed to the assistant",
                    entity=entity_id,
                )
            entity_ids.append(entity_id)
        if not (query.name or query.area or query.floor):
            if not entity_ids:
                raise FuopsValidationError(
                    "no_target", "Say which device or area the action is for"
                )
            return entity_ids

        filter_domains = _filter_domains(description)
        domains = set(query.domains) or filter_domains
        if filter_domains:
            domains = domains & filter_domains if domains else filter_domains
            if not domains:
                raise FuopsValidationError(
                    "action_not_supported",
                    f"{action} cannot be used on {', '.join(query.domains)} devices",
                    action=action,
                    entity=", ".join(query.domains),
                )
        constraints = intent.MatchTargetsConstraints(
            name=query.name,
            area_name=query.area,
            floor_name=query.floor,
            domains=domains or None,
            device_classes=query.device_classes or None,
            assistant=assistant,
        )
        result = intent.async_match_targets(self.hass, constraints, preferences)
        if not result.is_match:
            reason = result.no_match_reason
            if reason is intent.MatchFailedReason.DUPLICATE_NAME:
                candidates = self._candidates(constraints)
                raise FuopsValidationError(
                    "ambiguous_target",
                    f"Several devices are called '{result.no_match_name}': "
                    f"{', '.join(candidates)}. Say which one",
                    candidates=candidates,
                    name=str(result.no_match_name),
                )
            raise FuopsValidationError(
                "target_not_found",
                f"No exposed device matched ({_describe(query)})",
                target=_describe(query),
            )
        entity_ids.extend(
            state.entity_id
            for state in result.states
            if state.entity_id not in entity_ids
        )
        return entity_ids

    def _candidates(self, constraints: intent.MatchTargetsConstraints) -> list[str]:
        relaxed = intent.MatchTargetsConstraints(
            name=constraints.name,
            area_name=constraints.area_name,
            floor_name=constraints.floor_name,
            domains=constraints.domains,
            device_classes=constraints.device_classes,
            assistant=constraints.assistant,
            allow_duplicate_names=True,
        )
        result = intent.async_match_targets(self.hass, relaxed)
        return sorted(state.entity_id for state in result.states)

    async def async_check_permissions(
        self, user_id: str | None, entity_ids: Iterable[str]
    ) -> None:
        """Check that the calling user may control every entity."""
        if user_id is None:
            return
        user = await self.hass.auth.async_get_user(user_id)
        if user is None:
            raise FuopsValidationError(
                "unknown_user", "The user who asked for the plan does not exist"
            )
        for entity_id in entity_ids:
            if not user.permissions.check_entity(entity_id, POLICY_CONTROL):
                raise FuopsValidationError(
                    "not_allowed",
                    f"{user.name} is not allowed to control {entity_id}",
                    entity=entity_id,
                )

    def check_targets(
        self,
        action: str,
        description: dict[str, Any],
        entity_ids: list[str],
        data: Mapping[str, Any],
    ) -> tuple[list[Target], list[str]]:
        """Check that each entity fits the action and the data; return warnings."""
        if not entity_ids:
            raise FuopsValidationError(
                "no_target", "Say which device or area the action is for"
            )
        filters = _entity_filters(description)
        registry = er.async_get(self.hass)
        targets: list[Target] = []
        warnings: list[str] = []
        for entity_id in entity_ids:
            state = self.hass.states.get(entity_id)
            entry = registry.async_get(entity_id)
            if state is None and entry is None:
                raise FuopsValidationError(
                    "entity_not_found", f"No entity {entity_id}", entity=entity_id
                )
            if not any(_matches_filter(f, entity_id, state, entry) for f in filters):
                raise FuopsValidationError(
                    "action_not_supported",
                    f"{action} cannot be used on {entity_id}",
                    action=action,
                    entity=entity_id,
                )
            if state is None or state.state == STATE_UNAVAILABLE:
                warnings.append(
                    f"{entity_id} is unavailable right now; FUOPS will retry if it "
                    "is still unavailable when the plan runs"
                )
            else:
                check_capabilities(entity_id, state, data)
            name = (
                state.attributes.get(ATTR_FRIENDLY_NAME, entity_id)
                if state
                else entity_id
            )
            targets.append(
                Target(
                    entity_id=entity_id,
                    registry_id=entry.id if entry else None,
                    name=str(name),
                )
            )
        return targets, warnings

    def check_schema(
        self, action: str, entity_ids: list[str], data: Mapping[str, Any]
    ) -> None:
        """Run the data through the action's own schema."""
        domain, name = split_action(action)
        if TARGET_KEYS & set(data):
            raise FuopsValidationError(
                "target_in_data",
                "Give the target separately, not inside the action data",
            )
        try:
            json.dumps(dict(data))
        except TypeError, ValueError:
            raise FuopsValidationError(
                "data_not_json", "The action data must be plain JSON values"
            ) from None
        handler = self.hass.services.async_services_for_domain(domain).get(name)
        if handler is None:
            raise FuopsValidationError(
                "action_not_found", f"The action {action} does not exist", action=action
            )
        if handler.schema is None:
            return
        try:
            handler.schema({**data, ATTR_ENTITY_ID: list(entity_ids)})
        except probatio.Invalid as err:
            raise FuopsValidationError(
                "invalid_data",
                f"The data for {action} is not valid: {err}",
                action=action,
                error=str(err),
            ) from None

    async def async_check(
        self,
        action: str,
        entity_ids: list[str],
        data: Mapping[str, Any],
        description: dict[str, Any] | None = None,
    ) -> CheckedAction:
        """Run every check on an action with resolved entity IDs."""
        if description is None:
            description = await self.async_check_action(action)
        domain, name = split_action(action)
        action = f"{domain}.{name}"
        targets, warnings = self.check_targets(action, description, entity_ids, data)
        self.check_schema(action, entity_ids, data)
        return CheckedAction(
            action=action,
            targets=targets,
            data=dict(data),
            expected=expected_result(domain, name, data),
            summary=summarize(description, action, targets, data),
            warnings=warnings,
        )


async def async_undo_steps(
    validator: ActionValidator, checked: CheckedAction
) -> list[UndoStep]:
    """Return one undo step per target, or raise if the action cannot be undone."""
    domain, name = split_action(checked.action)
    hass = validator.hass
    if domain not in SENT_ONLY_DOMAINS and (opposite := OPPOSITES.get(name)):
        if hass.services.has_service(domain, opposite) and not (
            is_blocked(f"{domain}.{opposite}", validator.blocked)
        ):
            description = await validator.async_description(domain, opposite)
            return [
                UndoStep(
                    target=target,
                    action=f"{domain}.{opposite}",
                    expected=expected_result(domain, opposite, {}),
                    summary=summarize(
                        description, f"{domain}.{opposite}", [target], {}
                    ),
                    mode=UndoMode.ON_OFF,
                )
                for target in checked.targets
            ]
    elif domain not in SENT_ONLY_DOMAINS and name in RESTORABLE:
        field_name, source = RESTORABLE[name]
        if set(checked.data) == {field_name}:
            return [
                UndoStep(
                    target=target,
                    action=checked.action,
                    expected=None,
                    summary=restore_summary(target, field_name, None),
                    mode=UndoMode.VALUE,
                    field=field_name,
                    source=source,
                )
                for target in checked.targets
            ]
    raise FuopsValidationError(
        "no_undo",
        f"{checked.action} cannot be undone afterwards, so it cannot be planned "
        "for a while",
        action=checked.action,
    )


def restore_summary(target: Target, field_name: str | None, value: Any) -> str:
    """Return an English one-liner like "Put back: House mode (option=Home)"."""
    text = f"Put back: {target.name or target.entity_id}"
    if field_name is not None and value is not None:
        text += f" ({field_name}={value})"
    return text


def read_old_value(domain: str, source: str, state: State | None) -> Any:
    """Return the value to put back, or None if it cannot be read."""
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    if source != "state":
        return state.attributes.get(source)
    if domain in NUMERIC_VALUE_DOMAINS:
        try:
            return float(state.state)
        except ValueError:
            return None
    return state.state


def _entity_filters(description: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return the entity filters of an action's target, or [] if it has none."""
    target = description.get("target")
    if not isinstance(target, dict) or "entity" not in target:
        return []
    entity = target["entity"]
    if entity is None:
        return [{}]
    if isinstance(entity, dict):
        return [entity]
    return [item for item in entity if isinstance(item, dict)] or [{}]


def _filter_domains(description: Mapping[str, Any]) -> set[str]:
    domains: set[str] = set()
    for entity_filter in _entity_filters(description):
        value = entity_filter.get("domain")
        if not value:
            return set()
        domains.update([value] if isinstance(value, str) else value)
    return domains


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _matches_filter(
    entity_filter: Mapping[str, Any],
    entity_id: str,
    state: State | None,
    entry: er.RegistryEntry | None,
) -> bool:
    """Return True if an entity matches one target filter of an action."""
    domains = _as_list(entity_filter.get("domain"))
    if domains and entity_id.partition(".")[0] not in domains:
        return False
    integrations = _as_list(entity_filter.get("integration"))
    if integrations and (entry is None or entry.platform not in integrations):
        return False
    device_classes = _as_list(entity_filter.get("device_class"))
    if device_classes:
        device_class = (state.attributes.get("device_class") if state else None) or (
            entry.device_class or entry.original_device_class if entry else None
        )
        if device_class not in device_classes:
            return False
    features = _as_list(entity_filter.get("supported_features"))
    if features and state is not None:
        supported = int(state.attributes.get(ATTR_SUPPORTED_FEATURES, 0) or 0)
        masks = [int(feature) for feature in features if isinstance(feature, int)]
        if masks and not any(supported & mask == mask for mask in masks):
            return False
    return True


def check_capabilities(entity_id: str, state: State, data: Mapping[str, Any]) -> None:
    """Check data values against what the entity says it supports."""
    attributes = state.attributes
    for field_name, list_attribute in OPTION_FIELDS.items():
        if field_name not in data or list_attribute not in attributes:
            continue
        allowed = attributes[list_attribute] or []
        if data[field_name] not in allowed:
            raise FuopsValidationError(
                "invalid_option",
                f"{entity_id} does not support {field_name} '{data[field_name]}'; "
                f"it supports: {', '.join(map(str, allowed))}",
                entity=entity_id,
                field=field_name,
                value=str(data[field_name]),
                allowed=", ".join(map(str, allowed)),
            )
    ranges: dict[str, tuple[Any, Any]] = dict(FIXED_RANGES)
    for field_name, (low_attr, high_attr) in RANGE_FIELDS.items():
        if low_attr in attributes and high_attr in attributes:
            ranges[field_name] = (attributes[low_attr], attributes[high_attr])
    for field_name, (low, high) in ranges.items():
        if field_name not in data:
            continue
        value = data[field_name]
        if not isinstance(value, int | float) or isinstance(value, bool):
            continue
        if not low <= value <= high:
            raise FuopsValidationError(
                "out_of_range",
                f"{field_name} {value} is outside {low}–{high} for {entity_id}",
                entity=entity_id,
                field=field_name,
                value=str(value),
                min=str(low),
                max=str(high),
            )
    step = attributes.get("step")
    if "value" in data and isinstance(step, int | float) and step > 0:
        value, low = data["value"], attributes.get("min", 0)
        if isinstance(value, int | float):
            steps = (value - low) / step
            if not math.isclose(steps, round(steps), abs_tol=1e-6):
                raise FuopsValidationError(
                    "out_of_range",
                    f"value {value} is not a multiple of the step {step} "
                    f"for {entity_id}",
                    entity=entity_id,
                    field="value",
                    value=str(value),
                    min=str(low),
                    max=str(attributes.get("max")),
                )


def expected_result(domain: str, name: str, data: Mapping[str, Any]) -> Expected | None:
    """Return what to check after the action, or None for "sent only"."""
    if domain in SENT_ONLY_DOMAINS:
        return None
    if name == "turn_on":
        if data.get("brightness_pct") == 0 or data.get("brightness") == 0:
            return Expected(states=[STATE_OFF])
        return Expected(not_states=NOT_ON)
    if name == "turn_off":
        return Expected(states=[STATE_OFF])
    if name == "select_option" and "option" in data:
        return Expected(states=[str(data["option"])])
    if name == "set_hvac_mode" and "hvac_mode" in data:
        return Expected(states=[str(data["hvac_mode"])])
    if name == "set_value" and "value" in data:
        return Expected(attribute="state", value=data["value"])
    if name in STATE_RESULTS:
        return Expected(states=STATE_RESULTS[name])
    if name in ATTRIBUTE_RESULTS:
        field_name, attribute = ATTRIBUTE_RESULTS[name]
        other_fields = set(data) - {field_name}
        if field_name in data and not other_fields:
            return Expected(attribute=attribute, value=data[field_name])
    return None


def result_matches(expected: Expected, state: State | None) -> bool:
    """Return True if the state shows the expected result."""
    if state is None:
        return False
    if expected.states is not None:
        return state.state in expected.states
    if expected.not_states is not None:
        return state.state not in expected.not_states
    if expected.attribute == "state":
        return same_value(state.state, expected.value)
    if expected.attribute is not None:
        return same_value(state.attributes.get(expected.attribute), expected.value)
    return True


def same_value(actual: Any, expected: Any) -> bool:
    """Return True if two state values are the same (numbers within rounding)."""
    if isinstance(expected, int | float) and not isinstance(expected, bool):
        try:
            return math.isclose(float(actual), float(expected), abs_tol=1e-6)
        except TypeError, ValueError:
            return False
    return str(actual) == str(expected)


def summarize(
    description: Mapping[str, Any],
    action: str,
    targets: list[Target],
    data: Mapping[str, Any],
) -> str:
    """Return an English one-liner like "Turn on: Varmepumpe (hvac_mode=heat)"."""
    title = description.get("name") or action.partition(".")[2].replace("_", " ")
    title = str(title)[:1].upper() + str(title)[1:]
    names = ", ".join(target.name or target.entity_id for target in targets)
    text = f"{title}: {names}"
    if data:
        text += " (" + ", ".join(f"{key}={value}" for key, value in data.items()) + ")"
    return text


def _describe(query: TargetQuery) -> str:
    parts = []
    if query.name:
        parts.append(f"name '{query.name}'")
    if query.area:
        parts.append(f"area '{query.area}'")
    if query.floor:
        parts.append(f"floor '{query.floor}'")
    if query.domains:
        parts.append(f"domain {', '.join(query.domains)}")
    return ", ".join(parts)
