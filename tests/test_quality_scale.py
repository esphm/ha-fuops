"""Check the quality scale tracker, which hassfest skips for custom integrations."""

from pathlib import Path
from typing import Any

from homeassistant.util.yaml import load_yaml_dict
import pytest

QUALITY_SCALE = (
    Path(__file__).parent.parent / "custom_components" / "fuops" / "quality_scale.yaml"
)

# Rules per tier, from script/hassfest/quality_scale.py at Home Assistant 2026.12.0.
BRONZE = {
    "action-setup",
    "appropriate-polling",
    "brands",
    "common-modules",
    "config-flow",
    "config-flow-test-coverage",
    "dependency-transparency",
    "docs-actions",
    "docs-conditions",
    "docs-high-level-description",
    "docs-installation-instructions",
    "docs-removal-instructions",
    "docs-triggers",
    "entity-event-setup",
    "entity-unique-id",
    "has-entity-name",
    "runtime-data",
    "test-before-configure",
    "test-before-setup",
    "unique-config-entry",
}
SILVER = {
    "action-exceptions",
    "config-entry-unloading",
    "docs-configuration-parameters",
    "docs-installation-parameters",
    "entity-unavailable",
    "integration-owner",
    "log-when-unavailable",
    "parallel-updates",
    "reauthentication-flow",
    "test-coverage",
}
GOLD = {
    "devices",
    "diagnostics",
    "discovery",
    "discovery-update-info",
    "docs-data-update",
    "docs-examples",
    "docs-known-limitations",
    "docs-supported-devices",
    "docs-supported-functions",
    "docs-troubleshooting",
    "docs-use-cases",
    "dynamic-devices",
    "entity-category",
    "entity-device-class",
    "entity-disabled-by-default",
    "entity-translations",
    "exception-translations",
    "icon-translations",
    "reconfiguration-flow",
    "repair-issues",
    "stale-devices",
}
PLATINUM = {"async-dependency", "inject-websession", "strict-typing"}


def _rules() -> dict[str, Any]:
    rules: dict[str, Any] = load_yaml_dict(QUALITY_SCALE)["rules"]
    return rules


def _status(value: Any) -> str:
    return value if isinstance(value, str) else value["status"]


def test_every_rule_is_listed() -> None:
    assert set(_rules()) == BRONZE | SILVER | GOLD | PLATINUM


@pytest.mark.parametrize("rule", sorted(BRONZE | SILVER | GOLD | PLATINUM))
def test_status_is_valid(rule: str) -> None:
    value = _rules()[rule]
    assert _status(value) in {"done", "todo", "exempt"}
    if _status(value) == "exempt":
        assert isinstance(value, dict)
        assert value.get("comment"), f"{rule}: an exemption needs a reason"


@pytest.mark.parametrize("rule", sorted(BRONZE | SILVER))
def test_silver_is_complete(rule: str) -> None:
    assert _status(_rules()[rule]) in {"done", "exempt"}


def test_nothing_left_to_do() -> None:
    assert [rule for rule, value in _rules().items() if _status(value) == "todo"] == []
