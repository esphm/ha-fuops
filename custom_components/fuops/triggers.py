"""Person reminders: find the person and the zone, and check a state change.

A person reminder is sent when a person arrives at or leaves a zone (home by
default). Only person entities are used: their state is ``home``, ``not_home`` or
the name of the zone they are in.
"""

from __future__ import annotations

from homeassistant.const import STATE_HOME, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State

from .models import Trigger, TriggerEvent
from .receivers import SELF_WORDS, Receiver
from .validator import FuopsValidationError

HOME_ZONE = "zone.home"
HOME_WORDS = frozenset({"home", "hjem", "hjemme", "huset", "zone.home"})
INVALID_STATES = frozenset({STATE_UNAVAILABLE, STATE_UNKNOWN})


def _name(state: State) -> str:
    return str(state.attributes.get("friendly_name") or state.entity_id)


def resolve_person(
    hass: HomeAssistant,
    name: str | None,
    user_id: str | None,
    receiver: Receiver | None,
) -> State:
    """Return the person by name; else the asking user's; else the receiver's."""
    people = hass.states.async_all("person")
    names = ", ".join(sorted(_name(state) for state in people))
    wanted = (name or "").strip().casefold()
    if wanted and wanted not in SELF_WORDS:
        exact = [
            state
            for state in people
            if wanted in (state.entity_id, state.object_id, _name(state).casefold())
        ]
        first_word = [
            state for state in people if _name(state).casefold().split(" ")[0] == wanted
        ]
        found = exact or first_word
        if len(found) == 1:
            return found[0]
        raise FuopsValidationError(
            "person_not_found",
            f"No single person is called '{name}'. People: {names}",
            name=str(name),
            names=names,
        )
    users = [user_id] if user_id else []
    if receiver is not None:
        users.extend(receiver.users)
    for linked in users:
        for state in people:
            if state.attributes.get("user_id") == linked:
                return state
    raise FuopsValidationError(
        "person_needed",
        f"Say whose arrival or departure it is. People: {names}",
        names=names,
    )


def resolve_zone(hass: HomeAssistant, zone: str | None) -> tuple[str, str, str]:
    """Return (zone entity ID, the person state in it, zone name)."""
    wanted = (zone or "").strip().casefold()
    if not wanted or wanted in HOME_WORDS:
        home = hass.states.get(HOME_ZONE)
        return HOME_ZONE, STATE_HOME, _name(home) if home else "Home"
    zones = hass.states.async_all("zone")
    for state in zones:
        if wanted in (state.entity_id, state.object_id, _name(state).casefold()):
            if state.entity_id == HOME_ZONE:
                return HOME_ZONE, STATE_HOME, _name(state)
            return state.entity_id, _name(state), _name(state)
    names = ", ".join(sorted(_name(state) for state in zones))
    raise FuopsValidationError(
        "zone_not_found",
        f"No zone is called '{zone}'. Zones: {names}",
        zone=str(zone),
        names=names,
    )


def is_valid(state: str | None) -> bool:
    """Return True for a real location (not unknown or unavailable)."""
    return state is not None and state not in INVALID_STATES


def fires(trigger: Trigger, old: str | None, new: str | None) -> bool:
    """Return True if a change from ``old`` to ``new`` sends the reminder."""
    if not is_valid(old) or not is_valid(new) or old == new:
        return False
    if trigger.event is TriggerEvent.ARRIVE:
        return new == trigger.zone_state
    return old == trigger.zone_state


def already_there_warning(trigger: Trigger, current: str | None) -> str | None:
    """Return a warning when the reminder cannot fire on the next change."""
    if trigger.event is TriggerEvent.ARRIVE and current == trigger.zone_state:
        return (
            f"{trigger.person_name} is at {trigger.zone_name} now; the reminder "
            "is sent the next time they arrive"
        )
    if (
        trigger.event is TriggerEvent.LEAVE
        and is_valid(current)
        and current != trigger.zone_state
    ):
        return (
            f"{trigger.person_name} is not at {trigger.zone_name} now; the "
            "reminder is sent the next time they leave"
        )
    return None
