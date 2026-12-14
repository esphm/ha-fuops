"""Constants for FUOPS – Planned Actions."""

from datetime import timedelta
from typing import Final

DOMAIN: Final = "fuops"

MIN_HA_VERSION: Final = "2026.12.0"

STORAGE_KEY: Final = "fuops.plans"
STORAGE_VERSION: Final = 1
STORAGE_MINOR_VERSION: Final = 3

# Config entry data (setup and reconfigure flow)
CONF_CALENDAR_MODE: Final = "calendar_mode"
CALENDAR_MODE_OWN: Final = "own"
CALENDAR_MODE_MIRROR: Final = "mirror"
CONF_CALENDAR_NAME: Final = "calendar_name"
CONF_CALENDAR_ENTITY: Final = "calendar_entity"
DEFAULT_CALENDAR_NAME: Final = "Planned actions"

# Options flow
CONF_RETRY_COUNT: Final = "retry_count"
CONF_RETRY_DELAYS: Final = "retry_delays_min"
CONF_GRACE_MINUTES: Final = "grace_minutes"
CONF_VERIFY_TIMEOUT: Final = "verify_timeout_s"
CONF_HISTORY_DAYS: Final = "history_days"
CONF_DAYTIME_RULE: Final = "daytime_rule"
CONF_DAYTIME_START: Final = "daytime_start"
CONF_DAYTIME_END: Final = "daytime_end"
CONF_BLOCKED_ACTIONS: Final = "blocked_actions"
CONF_ROUTE_DELAYED: Final = "route_delayed_commands"
CONF_REMINDER_GRACE: Final = "reminder_grace_minutes"

# Reminder receivers (config subentries)
SUBENTRY_RECEIVER: Final = "receiver"
CONF_NOTIFY_ENTITY: Final = "notify_entity"
CONF_NOTIFY_ACTION: Final = "notify_action"
CONF_SCRIPT: Final = "script"
CONF_USERS: Final = "users"
CONF_DEVICES: Final = "devices"
CONF_DEFAULT: Final = "default"
CONF_EXTRA_DATA: Final = "data"

DEFAULT_RETRY_COUNT: Final = 3
DEFAULT_RETRY_DELAYS: Final = (1, 5, 15)
DEFAULT_GRACE_MINUTES: Final = 5
DEFAULT_VERIFY_TIMEOUT: Final = 30
DEFAULT_HISTORY_DAYS: Final = 30
DEFAULT_DAYTIME_START: Final = "01:00:00"
DEFAULT_DAYTIME_END: Final = "06:59:00"
DEFAULT_BLOCKED_ACTIONS: Final = ("lock.*", "alarm_control_panel.alarm_disarm")
DEFAULT_ROUTE_DELAYED: Final = True
DEFAULT_REMINDER_GRACE: Final = 30

# Actions that are never allowed, whatever the options say: they have no entity
# target, or they control Home Assistant itself.
ALWAYS_BLOCKED_DOMAINS: Final = frozenset(
    {
        "backup",
        "fuops",
        "hassio",
        "homeassistant",
        "logger",
        "notify",
        "persistent_notification",
        "python_script",
        "recorder",
        "rest_command",
        "shell_command",
        "system_log",
        "update",
    }
)

# Actions whose result cannot be read back from a state: "sent" is success.
SENT_ONLY_DOMAINS: Final = frozenset(
    {"automation", "button", "input_button", "scene", "script"}
)

MIN_LEAD_TIME: Final = timedelta(seconds=30)
ACTION_TIMEOUT: Final = 60
MIRROR_CHECK_INTERVAL: Final = timedelta(minutes=5)
# A deleted event must still be missing this long after it was first missed.
MIRROR_CONFIRM_AFTER: Final = MIRROR_CHECK_INTERVAL - timedelta(minutes=1)
EVENT_DURATION: Final = timedelta(minutes=15)
# A reminder sent later than this after its time says it was delayed.
REMINDER_LATE_AFTER: Final = timedelta(minutes=1)
CLEANUP_INTERVAL: Final = timedelta(hours=1)
MAX_SENSOR_PLANS: Final = 20
# "For N hours": how long the first step may last.
MIN_DURATION: Final = timedelta(minutes=1)
MAX_DURATION: Final = timedelta(days=365)

SIGNAL_PLANS_UPDATED: Final = "fuops_plans_updated"
EVENT_PLAN: Final = "fuops_plan"
NOTIFICATION_PREFIX: Final = "fuops_"
ISSUE_TARGET_MISSING: Final = "target_missing"
