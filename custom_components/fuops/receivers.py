"""Reminder receivers: who gets a reminder, and how it is sent.

A receiver is a config subentry with one delivery:

- a notify entity, sent with ``notify.send_message`` (ntfy and other modern
  integrations),
- a notify action like ``notify.mobile_app_phone`` (the companion app), with
  optional extra ``data``,
- a script, called with ``title``, ``message``, ``plan_id`` and ``due``, so the
  user decides everything else (tags, buttons, announcements, quiet hours).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import SelectOptionDict

from .const import (
    CONF_DEFAULT,
    CONF_DEVICES,
    CONF_EXTRA_DATA,
    CONF_NOTIFY_ACTION,
    CONF_NOTIFY_ENTITY,
    CONF_SCRIPT,
    CONF_USERS,
    SUBENTRY_RECEIVER,
)
from .validator import FuopsValidationError

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry, ConfigSubentry

# Words that mean "the person asking", not a receiver name.
SELF_WORDS = frozenset({"meg", "me", "myself", "jeg", "i", "self", "default"})


@dataclass(frozen=True, slots=True)
class Receiver:
    """One reminder receiver."""

    receiver_id: str
    name: str
    notify_entity: str | None = None
    notify_action: str | None = None
    script: str | None = None
    users: tuple[str, ...] = ()
    devices: tuple[str, ...] = ()
    default: bool = False
    extra_data: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_subentry(cls, subentry: ConfigSubentry) -> Receiver:
        """Read a receiver from its config subentry."""
        data = subentry.data
        return cls(
            receiver_id=subentry.subentry_id,
            name=subentry.title,
            notify_entity=data.get(CONF_NOTIFY_ENTITY) or None,
            notify_action=data.get(CONF_NOTIFY_ACTION) or None,
            script=data.get(CONF_SCRIPT) or None,
            users=tuple(data.get(CONF_USERS) or ()),
            devices=tuple(data.get(CONF_DEVICES) or ()),
            default=bool(data.get(CONF_DEFAULT, False)),
            extra_data=dict(data.get(CONF_EXTRA_DATA) or {}),
        )

    @property
    def delivery(self) -> str:
        """Return a short description of how the receiver is reached."""
        return self.notify_entity or self.notify_action or self.script or "-"


def receivers(entry: ConfigEntry[Any]) -> list[Receiver]:
    """Return the configured receivers, sorted by name."""
    return sorted(
        (
            Receiver.from_subentry(subentry)
            for subentry in entry.get_subentries_of_type(SUBENTRY_RECEIVER)
        ),
        key=lambda receiver: receiver.name.casefold(),
    )


def get_receiver(
    entry: ConfigEntry[Any], receiver_id: str | None, name: str | None = None
) -> Receiver | None:
    """Return a receiver by its subentry ID, or one added again with the same name."""
    configured = receivers(entry)
    for receiver in configured:
        if receiver.receiver_id == receiver_id:
            return receiver
    if name:
        for receiver in configured:
            if receiver.name.casefold() == name.casefold():
                return receiver
    return None


def resolve_receiver(
    entry: ConfigEntry[Any],
    name: str | None,
    user_id: str | None,
    device_id: str | None,
) -> Receiver:
    """Pick the receiver: by name, else the user's, else the device's, else default."""
    configured = receivers(entry)
    names = ", ".join(receiver.name for receiver in configured)
    if not configured:
        raise FuopsValidationError(
            "no_receivers",
            "No reminder receivers are set up in FUOPS",
        )
    wanted = (name or "").strip()
    if wanted and wanted.casefold() not in SELF_WORDS:
        for receiver in configured:
            if receiver.name.casefold() == wanted.casefold():
                return receiver
        raise FuopsValidationError(
            "receiver_not_found",
            f"No reminder receiver is called '{wanted}'. Receivers: {names}",
            name=wanted,
            names=names,
        )
    for linked, key in ((user_id, "users"), (device_id, "devices")):
        if linked:
            for receiver in configured:
                if linked in getattr(receiver, key):
                    return receiver
    for receiver in configured:
        if receiver.default:
            return receiver
    raise FuopsValidationError(
        "no_default_receiver",
        f"Say who should get the reminder. Receivers: {names}",
        names=names,
    )


def check_receiver(hass: HomeAssistant, receiver: Receiver) -> str | None:
    """Raise if the receiver cannot be reached; return a warning if unavailable."""
    if receiver.notify_entity:
        state = hass.states.get(receiver.notify_entity)
        if (
            state is None
            and er.async_get(hass).async_get(receiver.notify_entity) is None
        ):
            raise _unreachable(receiver)
        if state is None or state.state == "unavailable":
            return f"{receiver.notify_entity} is unavailable right now"
        return None
    if receiver.notify_action:
        domain, _, service = receiver.notify_action.partition(".")
        if not hass.services.has_service(domain, service):
            raise _unreachable(receiver)
        return None
    if receiver.script:
        if not hass.services.has_service("script", receiver.script.partition(".")[2]):
            raise _unreachable(receiver)
        return None
    raise _unreachable(receiver)


def _unreachable(receiver: Receiver) -> FuopsValidationError:
    return FuopsValidationError(
        "receiver_unreachable",
        f"The reminder receiver {receiver.name} ({receiver.delivery}) does not exist",
        receiver=receiver.name,
        delivery=receiver.delivery,
    )


async def async_deliver(
    hass: HomeAssistant,
    receiver: Receiver,
    *,
    title: str,
    message: str,
    plan_id: str,
    due: datetime,
    context: Context,
) -> None:
    """Send the reminder. Raises on failure."""
    if receiver.notify_entity:
        await hass.services.async_call(
            "notify",
            "send_message",
            {"entity_id": receiver.notify_entity, "title": title, "message": message},
            blocking=True,
            context=context,
        )
    elif receiver.notify_action:
        domain, _, service = receiver.notify_action.partition(".")
        data: dict[str, Any] = {"title": title, "message": message}
        if receiver.extra_data:
            data["data"] = dict(receiver.extra_data)
        await hass.services.async_call(
            domain, service, data, blocking=True, context=context
        )
    elif receiver.script:
        await hass.services.async_call(
            "script",
            receiver.script.partition(".")[2],
            {
                "title": title,
                "message": message,
                "plan_id": plan_id,
                "due": due.isoformat(),
            },
            blocking=True,
            context=context,
        )
    else:
        raise _unreachable(receiver)


def user_options(users: Iterable[Any]) -> list[SelectOptionDict]:
    """Return select options for the people who can be linked to a receiver."""
    return [
        SelectOptionDict(value=user.id, label=user.name or user.id)
        for user in users
        if not user.system_generated and user.is_active
    ]
