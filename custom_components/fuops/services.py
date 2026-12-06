"""FUOPS actions, registered once in async_setup."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.const import ATTR_ENTITY_ID, ENTITY_MATCH_ALL
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, service
import probatio

from .const import DOMAIN
from .models import PlanSource
from .planner import (
    PlanRequest,
    RemindRequest,
    async_plan,
    async_remind,
    parse_time,
    plan_summary,
)
from .validator import FuopsValidationError

if TYPE_CHECKING:
    from .manager import FuopsManager

ATTR_WHEN = "when"
ATTR_ACTION = "action"
ATTR_DATA = "data"
ATTR_LANGUAGE = "language"
ATTR_PLAN_ID = "plan_id"

ATTR_MESSAGE = "message"
ATTR_TITLE = "title"
ATTR_RECEIVER = "receiver"

SERVICE_SCHEDULE = "schedule"
SERVICE_REMIND = "remind"
SERVICE_CANCEL = "cancel"
SERVICE_LIST = "list"
SERVICE_PARSE_TIME = "parse_time"
SERVICE_RUN_NOW = "run_now"

SCHEDULE_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_WHEN): cv.string,
        probatio.Required(ATTR_ACTION): cv.string,
        probatio.Optional(ATTR_DATA, default=dict): dict,
        probatio.Optional(ATTR_LANGUAGE): cv.string,
        **cv.ENTITY_SERVICE_FIELDS,
    }
)
REMIND_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_WHEN): cv.string,
        probatio.Required(ATTR_MESSAGE): cv.string,
        probatio.Optional(ATTR_TITLE): cv.string,
        probatio.Optional(ATTR_RECEIVER): cv.string,
        probatio.Optional(ATTR_LANGUAGE): cv.string,
    }
)
CANCEL_SCHEMA = probatio.Schema(
    {
        probatio.Exclusive(ATTR_PLAN_ID, "which"): cv.string,
        probatio.Exclusive(ATTR_ENTITY_ID, "which"): cv.entity_id,
    }
)
LIST_SCHEMA = probatio.Schema({probatio.Optional(ATTR_ENTITY_ID): cv.entity_id})
PARSE_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_WHEN): cv.string,
        probatio.Optional(ATTR_LANGUAGE): cv.string,
    }
)
RUN_NOW_SCHEMA = probatio.Schema({probatio.Required(ATTR_PLAN_ID): cv.string})


def service_error(err: FuopsValidationError) -> ServiceValidationError:
    """Turn a FUOPS error into a translated action error."""
    return ServiceValidationError(
        err.message,
        translation_domain=DOMAIN,
        translation_key=err.code,
        translation_placeholders=err.placeholders or None,
    )


async def async_check_plan_access(
    hass: HomeAssistant, manager: FuopsManager, user_id: str | None, plan_id: str
) -> None:
    """Check that the calling user may cancel or run the plan.

    Allowed: an admin, the plan's creator, a user who may control all its
    targets, and calls without a user (automations).
    """
    if user_id is None:
        return
    plan = manager.get(plan_id)
    user = await hass.auth.async_get_user(user_id)
    if user is None:
        raise FuopsValidationError(
            "unknown_user", "The user who asked for the plan does not exist"
        )
    if user.is_admin or user_id == plan.created_by_user_id:
        return
    if plan.entity_ids and all(
        user.permissions.check_entity(entity_id, POLICY_CONTROL)
        for entity_id in plan.entity_ids
    ):
        return
    raise FuopsValidationError(
        "plan_not_yours",
        f"{user.name} may not change plan {plan_id}",
        plan_id=plan_id,
    )


def get_manager(hass: HomeAssistant) -> FuopsManager:
    """Return the manager of the loaded config entry, or raise."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_loaded"
        )
    manager: FuopsManager = entries[0].runtime_data.manager
    return manager


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the FUOPS actions."""

    async def schedule(call: ServiceCall) -> ServiceResponse:
        manager = get_manager(hass)
        if call.data.get(ATTR_ENTITY_ID) == ENTITY_MATCH_ALL:
            raise service_error(
                FuopsValidationError("no_target", "Name the entities, not 'all'")
            )
        entity_ids = sorted(await service.async_extract_entity_ids(call))
        request = PlanRequest(
            when=call.data[ATTR_WHEN],
            action=call.data[ATTR_ACTION],
            data=call.data[ATTR_DATA],
            source=PlanSource.SERVICE,
            context=call.context,
            language=call.data.get(ATTR_LANGUAGE, hass.config.language),
            entity_ids=entity_ids,
        )
        try:
            return await async_plan(manager, request)
        except FuopsValidationError as err:
            raise service_error(err) from None

    async def remind(call: ServiceCall) -> ServiceResponse:
        manager = get_manager(hass)
        request = RemindRequest(
            when=call.data[ATTR_WHEN],
            message=call.data[ATTR_MESSAGE],
            title=call.data.get(ATTR_TITLE),
            receiver=call.data.get(ATTR_RECEIVER),
            source=PlanSource.SERVICE,
            context=call.context,
            language=call.data.get(ATTR_LANGUAGE, hass.config.language),
        )
        try:
            return await async_remind(manager, request)
        except FuopsValidationError as err:
            raise service_error(err) from None

    async def cancel(call: ServiceCall) -> ServiceResponse:
        manager = get_manager(hass)
        if plan_id := call.data.get(ATTR_PLAN_ID):
            plan_ids = [plan_id]
        elif entity_id := call.data.get(ATTR_ENTITY_ID):
            plan_ids = [plan.plan_id for plan in manager.plans_for([entity_id])]
        else:
            raise service_error(
                FuopsValidationError("cancel_what", "Give a plan ID or an entity ID")
            )
        try:
            for plan_id in plan_ids:
                await async_check_plan_access(
                    hass, manager, call.context.user_id, plan_id
                )
            cancelled = [
                plan_summary(
                    await manager.async_cancel(
                        plan_id, manager.notifier.text("reason_cancelled_action")
                    )
                )
                for plan_id in plan_ids
            ]
        except FuopsValidationError as err:
            raise service_error(err) from None
        result: dict[str, Any] = {"cancelled": cancelled}
        return result

    async def list_plans(call: ServiceCall) -> ServiceResponse:
        manager = get_manager(hass)
        plans = (
            manager.plans_for([entity_id])
            if (entity_id := call.data.get(ATTR_ENTITY_ID))
            else manager.active_plans()
        )
        result: dict[str, Any] = {"plans": [plan_summary(plan) for plan in plans]}
        return result

    async def parse(call: ServiceCall) -> ServiceResponse:
        manager = get_manager(hass)
        try:
            parsed = parse_time(
                manager,
                call.data[ATTR_WHEN],
                call.data.get(ATTR_LANGUAGE, hass.config.language),
            )
        except FuopsValidationError as err:
            raise service_error(err) from None
        result: dict[str, Any] = {
            "due": parsed.due.isoformat(),
            "kind": parsed.kind.value,
            "normalized_text": parsed.normalized_text,
            "assumptions": [a.value for a in parsed.assumptions],
        }
        return result

    async def run_now(call: ServiceCall) -> ServiceResponse:
        manager = get_manager(hass)
        try:
            await async_check_plan_access(
                hass, manager, call.context.user_id, call.data[ATTR_PLAN_ID]
            )
            plan = await manager.async_run_now(call.data[ATTR_PLAN_ID])
        except FuopsValidationError as err:
            raise service_error(err) from None
        return plan_summary(plan)

    for name, handler, schema, response in (
        (SERVICE_SCHEDULE, schedule, SCHEDULE_SCHEMA, SupportsResponse.OPTIONAL),
        (SERVICE_REMIND, remind, REMIND_SCHEMA, SupportsResponse.OPTIONAL),
        (SERVICE_CANCEL, cancel, CANCEL_SCHEMA, SupportsResponse.OPTIONAL),
        (SERVICE_LIST, list_plans, LIST_SCHEMA, SupportsResponse.ONLY),
        (SERVICE_PARSE_TIME, parse, PARSE_SCHEMA, SupportsResponse.ONLY),
        (SERVICE_RUN_NOW, run_now, RUN_NOW_SCHEMA, SupportsResponse.OPTIONAL),
    ):
        hass.services.async_register(
            DOMAIN, name, handler, schema=schema, supports_response=response
        )
