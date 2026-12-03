"""Language-independent types for the time parser.

A language plugin turns a spoken time phrase into an aware datetime. Plugins are
pure Python: no Home Assistant imports, no clock reads (``now`` is passed in) and
no guessing. Anything a plugin does not understand is a ``TimeParseError``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time
from enum import StrEnum
from typing import Protocol


class TimeKind(StrEnum):
    """How the due time was given."""

    RELATIVE = "relative"
    """A delay from now, like "in 15 minutes".

    Added in UTC, so a DST change does not shift it.
    """

    ABSOLUTE = "absolute"
    """A wall-clock time, like "tomorrow at 16". Resolved in the local time zone."""


class Assumption(StrEnum):
    """Something the parser decided that the user did not say outright."""

    DAYTIME_RULE = "daytime_rule"
    """An hour in 12-hour form was moved to the afternoon, like "halv fire" → 15:30."""

    PART_OF_DAY = "part_of_day"
    """A part-of-day word decided AM or PM, like "i kveld"."""

    TODAY = "today"
    """No day was given and the time is still ahead today."""

    TOMORROW = "tomorrow"
    """No day was given and the time has passed today."""

    NEXT_WEEK = "next_week"
    """A weekday was given and its time has passed today, so next week."""

    NEXT_YEAR = "next_year"
    """A date without a year has passed this year, so next year."""

    WHOLE_HOUR = "whole_hour"
    """A clock time without minutes means minute 0."""

    DST_GAP = "dst_gap"
    """The wall time does not exist (spring forward), moved to the next valid minute."""

    DST_FOLD = "dst_fold"
    """The wall time happens twice (clocks fall back), the first one is used."""


class ParseErrorReason(StrEnum):
    """Why a phrase was not accepted: stable codes for messages and translations."""

    EMPTY = "empty"
    UNKNOWN_WORDS = "unknown_words"
    NO_TIME = "no_time"
    DATE_WITHOUT_TIME = "date_without_time"
    INVALID_TIME = "invalid_time"
    INVALID_DATE = "invalid_date"
    WEEKDAY_MISMATCH = "weekday_mismatch"
    TODAY_PASSED = "today_passed"
    PAST_DATE = "past_date"
    CONFLICT = "conflict"
    UNSUPPORTED_LANGUAGE = "unsupported_language"


class TimeParseError(Exception):
    """A phrase that the parser does not accept, with a stable reason code."""

    def __init__(
        self, reason: ParseErrorReason, message: str, **placeholders: str
    ) -> None:
        """Store the reason, an English message and its placeholders."""
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.placeholders = placeholders


@dataclass(frozen=True, slots=True)
class ParseOptions:
    """User options that change how phrases are read."""

    daytime_rule: bool = True
    """Move a 12-hour clock time in the window below to the afternoon."""

    daytime_start: time = time(1, 0)
    daytime_end: time = time(6, 59)


@dataclass(frozen=True, slots=True)
class ParsedTime:
    """A phrase that was understood."""

    due: datetime
    """Aware datetime in the time zone of ``now``."""

    kind: TimeKind
    normalized_text: str
    """The phrase after clean-up, for logs and debugging."""

    assumptions: tuple[Assumption, ...] = field(default=())


class TimeParser(Protocol):
    """A language plugin."""

    language: str
    """Base language code, like "nb"."""

    aliases: tuple[str, ...]
    """Other language codes that use this plugin, like "no"."""

    delay_trigger_sentences: tuple[str, ...]
    """Conversation-trigger templates for "<command> in <delay>" requests.

    Each template has a ``{command}`` and a ``{delay}`` wildcard; ``{delay}`` must
    parse as a relative time with this plugin.
    """

    def parse(self, text: str, now: datetime, options: ParseOptions) -> ParsedTime:
        """Parse ``text`` relative to the aware ``now``, or raise TimeParseError."""
        ...
