"""Norwegian Bokmål (nb) time phrases.

Reads the phrase as spoken or transcribed, for example "om et kvarter",
"i morgen klokka halv fire" or "på torsdag 24. desember klokken 16", and never
guesses: every word must be understood, or the phrase is rejected.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from enum import Enum, auto
import re

from .base import (
    Assumption,
    ParsedTime,
    ParseErrorReason,
    ParseOptions,
    TimeKind,
    TimeParseError,
)

WEEKDAYS = {
    "mandag": 0,
    "tirsdag": 1,
    "onsdag": 2,
    "torsdag": 3,
    "fredag": 4,
    "lørdag": 5,
    "søndag": 6,
}
WEEKDAY_NAMES_EN = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
MONTH_NAMES_EN = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
MONTHS = {
    "januar": 1,
    "jan": 1,
    "februar": 2,
    "feb": 2,
    "mars": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "mai": 5,
    "juni": 6,
    "jun": 6,
    "juli": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "oktober": 10,
    "okt": 10,
    "november": 11,
    "nov": 11,
    "desember": 12,
    "des": 12,
}

ONES = {
    "null": 0,
    "en": 1,
    "ett": 1,
    "et": 1,
    "ei": 1,
    "to": 2,
    "tre": 3,
    "fire": 4,
    "fem": 5,
    "seks": 6,
    "sju": 7,
    "syv": 7,
    "åtte": 8,
    "ni": 9,
    "ti": 10,
    "elleve": 11,
    "tolv": 12,
    "tretten": 13,
    "fjorten": 14,
    "femten": 15,
    "seksten": 16,
    "sytten": 17,
    "atten": 18,
    "nitten": 19,
}
TENS = {"tjue": 20, "tyve": 20, "tretti": 30, "tredve": 30, "førti": 40, "femti": 50}
DIGIT_WORDS = {
    "en": 1,
    "ett": 1,
    "to": 2,
    "tre": 3,
    "fire": 4,
    "fem": 5,
    "seks": 6,
    "sju": 7,
    "syv": 7,
    "åtte": 8,
    "ni": 9,
}
ORDINAL_ONES = {
    "første": 1,
    "andre": 2,
    "tredje": 3,
    "fjerde": 4,
    "femte": 5,
    "sjette": 6,
    "sjuende": 7,
    "syvende": 7,
    "åttende": 8,
    "niende": 9,
    "tiende": 10,
    "ellevte": 11,
    "tolvte": 12,
    "trettende": 13,
    "fjortende": 14,
    "femtende": 15,
    "sekstende": 16,
    "syttende": 17,
    "attende": 18,
    "nittende": 19,
}
ORDINAL_TENS = {"tjuende": 20, "tyvende": 20, "trettiende": 30, "tredevte": 30}
ORDINAL_DIGITS = {k: v for k, v in ORDINAL_ONES.items() if v < 10}

UNITS = {
    "sekund": 1,
    "sekunder": 1,
    "sek": 1,
    "minutt": 60,
    "minutter": 60,
    "min": 60,
    "kvarter": 900,
    "time": 3600,
    "timer": 3600,
    "dag": 86400,
    "dager": 86400,
    "døgn": 86400,
    "uke": 604800,
    "uker": 604800,
}
DAY_SECONDS = 86400

FILLERS = {"på", "den", "ved"}

# Spelling variants from speech-to-text, applied before splitting into words.
REWRITES = (
    (re.compile(r"\bklokk(?:a|en|e)\b"), "kl"),
    (re.compile(r"\bkl\.?\s*(?=\d)"), "kl "),
    (re.compile(r"\bkl\.(?=\s|$)"), "kl"),
    (
        re.compile(r"\b(?:imorgen|imorra|imorn|imårra|i morra|i morn|i mårra)\b"),
        "i morgen",
    ),
    (re.compile(r"\b(?:iovermorgen|iovermorra|i overmorra)\b"), "i overmorgen"),
    (re.compile(r"\bidag\b"), "i dag"),
    (re.compile(r"\bikveld\b"), "i kveld"),
    (re.compile(r"\binatt\b"), "i natt"),
    (re.compile(r"\bi\s+ettermiddag\b"), "i_ettermiddag"),
    (re.compile(r"\bi\s+formiddag\b"), "i_formiddag"),
    (re.compile(r"\b(jan|feb|mar|apr|jun|jul|aug|sept|sep|okt|nov|des)\."), r"\1"),
)

CLOCK_END_RE = re.compile(r"(\b(?:kl|halv|over|på|kvart)\s+\d{1,2}(?:[:.]\d{2})?)\.$")
DECIMAL_RE = re.compile(r"^\d+\.\d+$")
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[t ]\d{2}:\d{2}")
CLOCK_RE = re.compile(r"^(\d{1,2})(?:[:.](\d{2}))?$")
COMPACT_CLOCK_RE = re.compile(r"^(\d{1,2})(\d{2})$")
DATE_RE = re.compile(r"^(\d{1,2})[./](\d{1,2})(?:[./](\d{4}))?$")
ORDINAL_RE = re.compile(r"^(\d{1,2})\.$")
YEAR_RE = re.compile(r"^(19|20|21)\d{2}$")


class PartOfDay(Enum):
    """Part-of-day words that decide AM or PM."""

    MORNING = auto()
    FORENOON = auto()
    AFTERNOON = auto()
    EVENING = auto()
    NIGHT = auto()


# 12-hour hours that move to the afternoon/evening for a part-of-day word.
PM_HOURS = {
    PartOfDay.AFTERNOON: range(1, 8),
    PartOfDay.EVENING: range(1, 12),
    PartOfDay.NIGHT: range(9, 12),
}
# Hours (24 h) that a part-of-day word allows; anything else is a contradiction.
PART_HOURS = {
    PartOfDay.MORNING: set(range(4, 12)),
    PartOfDay.FORENOON: set(range(6, 13)),
    PartOfDay.AFTERNOON: set(range(12, 20)),
    PartOfDay.EVENING: {*range(16, 24), 0},
    PartOfDay.NIGHT: {*range(20, 24), *range(7)},
}


class DayKind(Enum):
    """How the day was given."""

    TODAY = auto()
    TOMORROW = auto()
    OVERMORROW = auto()
    OFFSET = auto()
    DATE = auto()


@dataclass(slots=True)
class Clock:
    """A clock time as said."""

    hour: int
    minute: int
    twelve_hour: bool
    """The hour was said in 12-hour form (1–12), so AM/PM is open."""

    midnight: bool = False


@dataclass(slots=True)
class Day:
    """A day as said."""

    kind: DayKind
    offset: int = 0
    day: int = 0
    month: int = 0
    year: int | None = None


@dataclass(slots=True)
class Phrase:
    """What the scanner found."""

    day: Day | None = None
    weekday: int | None = None
    next_weekday: bool = False
    part: PartOfDay | None = None
    part_implies_today: bool = False
    clock: Clock | None = None
    delay: timedelta | None = None
    delay_whole_days: bool = False
    unknown: list[str] = field(default_factory=list)


def _conflict(text: str) -> TimeParseError:
    return TimeParseError(
        ParseErrorReason.CONFLICT,
        f"The time phrase says two different things: {text}",
        text=text,
    )


def _cardinal(word: str) -> int | None:
    """Return the value of one number word, like "tjuefem" or "16"."""
    if word.isdigit():
        return int(word)
    if word in ONES:
        return ONES[word]
    if word in TENS:
        return TENS[word]
    for tens, value in TENS.items():
        if word.startswith(tens) and word[len(tens) :] in DIGIT_WORDS:
            return value + DIGIT_WORDS[word[len(tens) :]]
    return None


def _ordinal(word: str) -> int | None:
    """Return the value of an ordinal like "24.", "fjerde" or "tjuefjerde"."""
    if match := ORDINAL_RE.match(word):
        return int(match.group(1))
    if word in ORDINAL_ONES:
        return ORDINAL_ONES[word]
    if word in ORDINAL_TENS:
        return ORDINAL_TENS[word]
    for tens, value in TENS.items():
        if word.startswith(tens) and word[len(tens) :] in ORDINAL_DIGITS:
            return value + ORDINAL_DIGITS[word[len(tens) :]]
    return None


class _Scanner:
    """Reads the words of a phrase into a Phrase."""

    def __init__(self, words: list[str]) -> None:
        self.words = words
        self.pos = 0
        self.phrase = Phrase()

    def peek(self, offset: int = 0) -> str | None:
        index = self.pos + offset
        return self.words[index] if index < len(self.words) else None

    # --- numbers ---

    def number(self, offset: int = 0) -> tuple[int, int] | None:
        """Return (value, words used) for a cardinal number at pos + offset."""
        word = self.peek(offset)
        if word is None or (value := _cardinal(word)) is None:
            return None
        if word in TENS and (following := self.peek(offset + 1)) in DIGIT_WORDS:
            return value + DIGIT_WORDS[following], 2
        if (
            word in DIGIT_WORDS
            and self.peek(offset + 1) == "og"
            and (tens := self.peek(offset + 2)) in TENS
        ):
            # Old-style counting: "fem og tjue" is 25.
            return TENS[tens] + DIGIT_WORDS[word], 3
        return value, 1

    def ordinal(self) -> tuple[int, int] | None:
        word = self.peek() or ""
        if word in TENS and (following := self.peek(1)) in ORDINAL_DIGITS:
            return TENS[word] + ORDINAL_DIGITS[following], 2
        if (value := _ordinal(word)) is not None:
            return value, 1
        return None

    # --- the scan ---

    def scan(self) -> Phrase:
        matchers = (
            self.match_delay,
            self.match_day_words,
            self.match_part_of_day,
            self.match_special_clock,
            self.match_date,
            self.match_weekday,
            self.match_clock,
            self.match_filler,
        )
        while self.pos < len(self.words):
            if not any(matcher() for matcher in matchers):
                self.phrase.unknown.append(self.words[self.pos])
                self.pos += 1
        return self.phrase

    def match_filler(self) -> bool:
        if self.peek() in FILLERS:
            self.pos += 1
            return True
        return False

    def match_delay(self) -> bool:
        if self.peek() != "om":
            return False
        start = self.pos
        self.pos += 1
        total = 0.0
        whole_days = True
        while True:
            part = self.delay_part()
            if part is None:
                if total == 0:
                    self.pos = start
                    return False
                self.pos -= 1  # give back the trailing "og"
                break
            seconds, days_only = part
            total += seconds
            whole_days = whole_days and days_only
            if self.peek() != "og":
                break
            self.pos += 1
        if self.phrase.delay is not None:
            raise _conflict(" ".join(self.words))
        self.phrase.delay = timedelta(seconds=total)
        self.phrase.delay_whole_days = whole_days
        return True

    def delay_part(self) -> tuple[float, bool] | None:
        """Read one part of a delay, like "2 timer" or "et kvarter"."""
        word = self.peek()
        following = self.peek(1)
        if word in {"en", "ei"} and following == "halvtime":
            self.pos += 2
            return 1800, False
        if word in {"en", "ei"} and following == "halv" and self.peek(2) == "time":
            self.pos += 3
            return 1800, False
        if word in {"halvannen", "halvannet"} and following in UNITS:
            self.pos += 2
            unit = UNITS[following]
            return 1.5 * unit, False
        if word is not None and DECIMAL_RE.match(word) and following in UNITS:
            self.pos += 2
            return float(word) * UNITS[following], False
        if (number := self.number()) is None:
            return None
        value, used = number
        offset = used
        half = False
        if (
            self.peek(offset) == "og"
            and self.peek(offset + 1) in {"en", "ei", "et", "ett"}
            and self.peek(offset + 2) == "halv"
        ):
            half = True
            offset += 3
        unit_word = self.peek(offset)
        if unit_word not in UNITS:
            return None
        self.pos += offset + 1
        unit = UNITS[unit_word]
        return (value + (0.5 if half else 0)) * unit, unit >= DAY_SECONDS and not half

    def set_day(self, day: Day) -> None:
        if self.phrase.day is not None:
            raise _conflict(" ".join(self.words))
        self.phrase.day = day

    def match_day_words(self) -> bool:
        word, following = self.peek(), self.peek(1)
        if word != "i" or following is None:
            return False
        kinds = {
            "dag": DayKind.TODAY,
            "morgen": DayKind.TOMORROW,
            "overmorgen": DayKind.OVERMORROW,
        }
        if following not in kinds:
            return False
        self.pos += 2
        self.set_day(Day(kinds[following]))
        if following == "morgen" and self.peek() == "tidlig":
            self.pos += 1
            self.set_part(PartOfDay.MORNING)
        return True

    def set_part(self, part: PartOfDay, *, implies_today: bool = False) -> None:
        if self.phrase.part is not None and self.phrase.part is not part:
            raise _conflict(" ".join(self.words))
        self.phrase.part = part
        self.phrase.part_implies_today = self.phrase.part_implies_today or implies_today

    def match_part_of_day(self) -> bool:
        word, following = self.peek(), self.peek(1)
        pairs = {
            ("i", "kveld"): (PartOfDay.EVENING, True),
            ("i", "natt"): (PartOfDay.NIGHT, True),
            ("om", "morgenen"): (PartOfDay.MORNING, False),
            ("om", "formiddagen"): (PartOfDay.FORENOON, False),
            ("på", "formiddagen"): (PartOfDay.FORENOON, False),
            ("om", "ettermiddagen"): (PartOfDay.AFTERNOON, False),
            ("på", "ettermiddagen"): (PartOfDay.AFTERNOON, False),
            ("om", "kvelden"): (PartOfDay.EVENING, False),
            ("om", "natten"): (PartOfDay.NIGHT, False),
            ("om", "natta"): (PartOfDay.NIGHT, False),
        }
        singles = {
            "formiddag": (PartOfDay.FORENOON, False),
            "i_formiddag": (PartOfDay.FORENOON, True),
            "ettermiddag": (PartOfDay.AFTERNOON, False),
            "i_ettermiddag": (PartOfDay.AFTERNOON, True),
            # After a day: "i morgen kveld", "fredag kveld", "lørdag morgen".
            "kveld": (PartOfDay.EVENING, False),
            "morgen": (PartOfDay.MORNING, False),
            "natt": (PartOfDay.NIGHT, False),
            "tidlig": (PartOfDay.MORNING, False),
        }
        if word is not None and following is not None and (word, following) in pairs:
            part, today = pairs[(word, following)]
            self.pos += 2
        elif word in singles:
            part, today = singles[word]
            self.pos += 1
        else:
            return False
        self.set_part(part, implies_today=today)
        return True

    def set_clock(self, clock: Clock) -> None:
        if self.phrase.clock is not None:
            raise _conflict(" ".join(self.words))
        self.phrase.clock = clock

    def match_special_clock(self) -> bool:
        word = self.peek()
        if word == "midnatt":
            self.pos += 1
            self.set_clock(Clock(0, 0, twelve_hour=False, midnight=True))
            return True
        if word == "midt" and self.peek(1) == "på" and self.peek(2) == "dagen":
            self.pos += 3
            self.set_clock(Clock(12, 0, twelve_hour=False))
            return True
        return False

    def match_date(self) -> bool:
        word = self.peek() or ""
        if match := DATE_RE.match(word):
            day, month = int(match.group(1)), int(match.group(2))
            dotted_time = (
                "/" not in word
                and match.group(3) is None
                and (
                    not 1 <= month <= 12
                    or (self.pos > 0 and self.words[self.pos - 1] == "kl")
                )
            )
            if dotted_time or (match.group(3) and not YEAR_RE.match(match.group(3))):
                return False
            self.pos += 1
            year = int(match.group(3)) if match.group(3) else None
            self.set_day(Day(DayKind.DATE, day=day, month=month, year=year))
            return True
        ordinal = self.ordinal()
        number = self.number()
        for candidate in (ordinal, number):
            if candidate is None:
                continue
            value, used = candidate
            month_word = self.peek(used)
            if month_word in MONTHS:
                self.pos += used + 1
                year = None
                if (year_word := self.peek()) is not None and YEAR_RE.match(year_word):
                    year = int(year_word)
                    self.pos += 1
                self.set_day(
                    Day(DayKind.DATE, day=value, month=MONTHS[month_word], year=year)
                )
                return True
        return False

    def match_weekday(self) -> bool:
        word = self.peek()
        next_week = False
        offset = 0
        if word == "neste":
            next_week = True
            offset = 1
        elif word == "førstkommende":
            offset = 1
        weekday_word = self.peek(offset)
        if weekday_word not in WEEKDAYS:
            return False
        if self.phrase.weekday is not None:
            raise _conflict(" ".join(self.words))
        self.pos += offset + 1
        self.phrase.weekday = WEEKDAYS[weekday_word]
        self.phrase.next_weekday = next_week
        return True

    def match_clock(self) -> bool:
        start = self.pos
        has_kl = self.peek() == "kl"
        if has_kl:
            self.pos += 1
        clock = self.spoken_clock() or self.numeric_clock(has_kl=has_kl)
        if clock is None:
            self.pos = start
            return False
        self.set_clock(clock)
        return True

    def spoken_clock(self) -> Clock | None:
        """Read "halv fire", "kvart over tre", "fem på halv fem" and similar."""
        word = self.peek()
        if word == "halv" and (hour := self.number(1)) is not None:
            self.pos += 1 + hour[1]
            return _before_hour(hour[0], 30)
        if word == "kvart" and self.peek(1) in {"over", "på"}:
            if (hour := self.number(2)) is None:
                return None
            self.pos += 2 + hour[1]
            if self.words[self.pos - hour[1] - 1] == "over":
                return _at_hour(hour[0], 15)
            return _before_hour(hour[0], 15)
        minutes = self.number()
        if minutes is None or not 1 <= minutes[0] <= 29:
            return None
        used = minutes[1]
        direction = self.peek(used)
        if direction not in {"over", "på"}:
            return None
        if (
            self.peek(used + 1) == "halv"
            and (hour := self.number(used + 2)) is not None
        ):
            self.pos += used + 2 + hour[1]
            delta = minutes[0] if direction == "over" else -minutes[0]
            return _before_hour(hour[0], 30 - delta)
        if (hour := self.number(used + 1)) is None:
            return None
        self.pos += used + 1 + hour[1]
        if direction == "over":
            return _at_hour(hour[0], minutes[0])
        return _before_hour(hour[0], minutes[0])

    def numeric_clock(self, *, has_kl: bool) -> Clock | None:
        """Read "16", "16:30", "16.30", "16 30", "1630" or "seksten tretti"."""
        word = self.peek()
        if word is None:
            return None
        if (match := CLOCK_RE.match(word)) and (
            has_kl or match.group(2) or int(match.group(1)) <= 23
        ):
            hour_text, minute_text = match.group(1), match.group(2)
            self.pos += 1
            hour = int(hour_text)
            minute = int(minute_text) if minute_text else None
            leading_zero = len(hour_text) == 2 and hour_text.startswith("0")
        elif has_kl and (match := COMPACT_CLOCK_RE.match(word)):
            self.pos += 1
            hour, minute = int(match.group(1)), int(match.group(2))
            leading_zero = word.startswith("0") or hour > 12
        elif (number := self.number()) is not None and (has_kl or number[0] <= 23):
            hour, used = number
            self.pos += used
            minute = None
            leading_zero = False
        else:
            return None
        if minute is None:
            offset = 1 if has_kl and self.peek() == "og" else 0
            following = self.number(offset)
            if following is not None and (has_kl or hour >= 13) and following[0] >= 10:
                minute = following[0]
                self.pos += offset + following[1]
        minute = minute or 0
        if not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise TimeParseError(
                ParseErrorReason.INVALID_TIME,
                f"{hour:02d}:{minute:02d} is not a valid time of day",
                time=f"{hour:02d}:{minute:02d}",
            )
        return Clock(hour, minute, twelve_hour=1 <= hour <= 12 and not leading_zero)


def _at_hour(hour: int, minute: int) -> Clock:
    """Return "<minute> past <hour>" as said in 12-hour or 24-hour form."""
    _check_spoken_hour(hour)
    return Clock(hour % 24, minute, twelve_hour=1 <= hour <= 12)


def _before_hour(hour: int, minutes_before: int) -> Clock:
    """Return "<minutes_before> to <hour>", so "halv fire" is 3:30."""
    _check_spoken_hour(hour)
    previous = hour - 1 or 12
    return Clock(previous, 60 - minutes_before, twelve_hour=1 <= hour <= 12)


def _check_spoken_hour(hour: int) -> None:
    if not 1 <= hour <= 24:
        raise TimeParseError(
            ParseErrorReason.INVALID_TIME,
            f"{hour} is not an hour",
            time=str(hour),
        )


def _localize(
    day: date, clock: time, now: datetime, assumptions: list[Assumption]
) -> datetime:
    """Turn a local wall time into an aware datetime, handling DST."""
    zone = now.tzinfo
    naive = datetime.combine(day, clock)
    # A wall time in a DST gap does not survive a round trip through UTC;
    # step forward to the first minute that does. Gaps are at most a few hours.
    while (
        naive.replace(tzinfo=zone).astimezone(UTC).astimezone(zone).replace(tzinfo=None)
        != naive
    ):
        naive += timedelta(minutes=1)
    if naive != datetime.combine(day, clock):
        assumptions.append(Assumption.DST_GAP)
    first = naive.replace(tzinfo=zone, fold=0)
    if first.utcoffset() != naive.replace(tzinfo=zone, fold=1).utcoffset():
        assumptions.append(Assumption.DST_FOLD)
    # Normalise to the zone's own representation (keeps fold=0, the first one).
    return first.astimezone(UTC).astimezone(zone)


def _passed(value: datetime, now: datetime) -> bool:
    """Return True if ``value`` is not after ``now``, compared as instants.

    Comparing two times in the same zone ignores ``fold``, which would treat the
    second 02:30 of a DST fall-back night as the first one.
    """
    return value.astimezone(UTC) <= now.astimezone(UTC)


def _date_name(value: date) -> str:
    return f"{value.day} {MONTH_NAMES_EN[value.month - 1]} {value.year}"


class NorwegianParser:
    """Time phrases in Norwegian Bokmål."""

    language = "nb"
    aliases: tuple[str, ...] = ("no", "nb-no", "no-no")
    delay_trigger_sentences: tuple[str, ...] = (
        "{command} om {delay} (sekund|sekunder|minutt|minutter|min|time|timer"
        "|dag|dager|døgn|uke|uker)",
        "{command} om (et|ett|en|tre) kvarter",
        "{command} om (en|ei) halvtime",
        "{command} om (en|ei) halv time",
        "{command} om halvannen time",
    )

    def parse(self, text: str, now: datetime, options: ParseOptions) -> ParsedTime:
        """Parse ``text`` relative to ``now``."""
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        cleaned = self.clean(text)
        if not cleaned:
            raise TimeParseError(ParseErrorReason.EMPTY, "No time was given")
        if ISO_RE.match(cleaned):
            return self.parse_iso(text.strip(), cleaned, now)

        try:
            phrase = _Scanner(cleaned.split()).scan()
            if phrase.unknown:
                words = " ".join(phrase.unknown)
                raise TimeParseError(
                    ParseErrorReason.UNKNOWN_WORDS,
                    f"FUOPS did not understand these words in the time: {words}",
                    words=words,
                )
            parsed = self.resolve(phrase, cleaned, now, options)
        except OverflowError:
            raise TimeParseError(
                ParseErrorReason.INVALID_TIME,
                f"{text.strip()} is too far ahead",
                time=text.strip(),
            ) from None
        return ParsedTime(
            parsed.due,
            parsed.kind,
            parsed.normalized_text,
            tuple(dict.fromkeys(parsed.assumptions)),
        )

    @staticmethod
    def clean(text: str) -> str:
        """Lowercase, fix speech-to-text spellings and drop punctuation."""
        cleaned = text.strip().lower().replace("é", "e")
        cleaned = re.sub(r"(\d),(\d)", r"\1.\2", cleaned)  # 2,5 timer
        cleaned = re.sub(r"[,;!?«»\"“”]+", " ", cleaned)
        cleaned = re.sub(r"(?<!\d)\.(?=\s|$)", " ", cleaned)
        cleaned = re.sub(
            r"(\d{1,2}[./]\d{1,2}(?:[./]\d{4})?)\.(?=\s|$)", r"\1", cleaned
        )
        for pattern, replacement in REWRITES:
            cleaned = pattern.sub(replacement, cleaned)
        # A sentence-final full stop after a clock time ("Klokka 8.").
        cleaned = CLOCK_END_RE.sub(r"\1", cleaned.strip())
        return " ".join(cleaned.split())

    @staticmethod
    def parse_iso(raw: str, cleaned: str, now: datetime) -> ParsedTime:
        """Parse an ISO 8601 date and time, as sent by automations."""
        try:
            value = datetime.fromisoformat(raw)
        except ValueError as err:
            raise TimeParseError(
                ParseErrorReason.INVALID_DATE,
                f"{raw} is not a valid date and time",
                date=raw,
            ) from err
        assumptions: list[Assumption] = []
        if value.tzinfo is None:
            due = _localize(value.date(), value.time(), now, assumptions)
        else:
            due = value.astimezone(now.tzinfo)
        if _passed(due, now):
            raise TimeParseError(
                ParseErrorReason.PAST_DATE,
                f"{raw} is in the past",
                date=raw,
            )
        return ParsedTime(due, TimeKind.ABSOLUTE, cleaned, tuple(assumptions))

    def resolve(
        self, phrase: Phrase, cleaned: str, now: datetime, options: ParseOptions
    ) -> ParsedTime:
        """Turn the scanned parts into a due time."""
        assumptions: list[Assumption] = []
        clock = phrase.clock

        if phrase.delay is not None:
            if phrase.delay <= timedelta(0):
                raise TimeParseError(
                    ParseErrorReason.INVALID_TIME,
                    "The delay must be longer than zero",
                    time="0",
                )
            others = phrase.day or phrase.weekday is not None or phrase.part
            if clock is None and not others:
                due = (now.astimezone(UTC) + phrase.delay).astimezone(now.tzinfo)
                return ParsedTime(due, TimeKind.RELATIVE, cleaned)
            if clock is None or others or not phrase.delay_whole_days:
                raise _conflict(cleaned)
            phrase.day = Day(DayKind.OFFSET, offset=phrase.delay.days)

        if clock is None:
            if phrase.day is not None and phrase.day.kind is DayKind.DATE:
                raise TimeParseError(
                    ParseErrorReason.DATE_WITHOUT_TIME,
                    "A date needs a time of day, like 'klokka 16'",
                )
            raise TimeParseError(
                ParseErrorReason.NO_TIME,
                "No time of day was given, like 'klokka 16' or 'om 15 minutter'",
            )
        if clock.midnight and (phrase.day is not None or phrase.weekday is not None):
            raise _conflict(cleaned)
        explicit_day = phrase.day is not None

        wall = self.wall_time(clock, phrase.part, options, assumptions)
        today = now.date()

        def at(day: date) -> datetime:
            return _localize(day, wall, now, assumptions)

        day = phrase.day
        if day is None and phrase.part_implies_today and not clock.midnight:
            # "i natt"/"i kveld" after midnight is the coming night, unless it is
            # already that night (said between midnight and 06:00).
            night_after_midnight = (
                phrase.part in (PartOfDay.NIGHT, PartOfDay.EVENING)
                and wall.hour < 9
                and now.time() >= time(6, 0)
            )
            day = Day(DayKind.TOMORROW if night_after_midnight else DayKind.TODAY)
            if day.kind is DayKind.TODAY and _passed(at(today), now):
                raise TimeParseError(
                    ParseErrorReason.TODAY_PASSED,
                    f"{wall:%H:%M} today has already passed",
                    time=f"{wall:%H:%M}",
                )

        if day is not None:
            target = self.resolve_day(day, wall, now, assumptions)
            if phrase.weekday is not None and target.weekday() != phrase.weekday:
                raise self.weekday_mismatch(target, phrase.weekday)
            if (
                explicit_day
                and phrase.part in (PartOfDay.EVENING, PartOfDay.NIGHT)
                and wall.hour < 7
            ):
                # "i morgen kveld kl 12": the midnight after that evening.
                target += timedelta(days=1)
            return ParsedTime(
                at(target), TimeKind.ABSOLUTE, cleaned, tuple(assumptions)
            )

        if phrase.weekday is not None:
            if phrase.next_weekday:
                monday = today + timedelta(days=7 - today.weekday())
                target = monday + timedelta(days=phrase.weekday)
            else:
                target = today + timedelta(days=(phrase.weekday - today.weekday()) % 7)
                if _passed(at(target), now):
                    target += timedelta(days=7)
                    assumptions.append(Assumption.NEXT_WEEK)
            return ParsedTime(
                at(target), TimeKind.ABSOLUTE, cleaned, tuple(assumptions)
            )

        second = datetime.combine(today, wall).replace(tzinfo=now.tzinfo, fold=1)
        if not clock.midnight and _passed(at(today), now) and not _passed(second, now):
            # Clocks fell back and the first pass of this time is over: the
            # second pass is still ahead today.
            return ParsedTime(
                second.astimezone(UTC).astimezone(now.tzinfo),
                TimeKind.ABSOLUTE,
                cleaned,
                (
                    *(a for a in assumptions if a is not Assumption.DST_FOLD),
                    Assumption.TODAY,
                ),
            )
        if not _passed(at(today), now) and not clock.midnight:
            assumptions.append(Assumption.TODAY)
            return ParsedTime(at(today), TimeKind.ABSOLUTE, cleaned, tuple(assumptions))
        assumptions.append(Assumption.TOMORROW)
        tomorrow = today + timedelta(days=1)
        return ParsedTime(at(tomorrow), TimeKind.ABSOLUTE, cleaned, tuple(assumptions))

    @staticmethod
    def wall_time(
        clock: Clock,
        part: PartOfDay | None,
        options: ParseOptions,
        assumptions: list[Assumption],
    ) -> time:
        """Apply part-of-day words or the daytime rule to a 12-hour time."""
        hour = clock.hour
        if part is not None:
            if clock.twelve_hour:
                assumptions.append(Assumption.PART_OF_DAY)
                if part in (PartOfDay.NIGHT, PartOfDay.EVENING) and hour == 12:
                    hour = 0
                elif hour in PM_HOURS.get(part, ()):
                    hour += 12
            if not clock.midnight and hour not in PART_HOURS[part]:
                raise TimeParseError(
                    ParseErrorReason.CONFLICT,
                    f"{hour:02d}:{clock.minute:02d} is not in that part of the day",
                    text=f"{hour:02d}:{clock.minute:02d}",
                )
        elif clock.twelve_hour and options.daytime_rule:
            said = time(hour, clock.minute)
            if options.daytime_start <= said <= options.daytime_end:
                hour += 12
                assumptions.append(Assumption.DAYTIME_RULE)
        return time(hour, clock.minute)

    def resolve_day(
        self, day: Day, wall: time, now: datetime, assumptions: list[Assumption]
    ) -> date:
        """Return the calendar day for an explicit day."""
        today = now.date()
        if day.kind is DayKind.TODAY:
            if _passed(_localize(today, wall, now, []), now):
                raise TimeParseError(
                    ParseErrorReason.TODAY_PASSED,
                    f"{wall:%H:%M} today has already passed",
                    time=f"{wall:%H:%M}",
                )
            return today
        if day.kind is DayKind.TOMORROW:
            return today + timedelta(days=1)
        if day.kind is DayKind.OVERMORROW:
            return today + timedelta(days=2)
        if day.kind is DayKind.OFFSET:
            return today + timedelta(days=day.offset)
        return self.resolve_date(day, wall, now, assumptions)

    @staticmethod
    def resolve_date(
        day: Day, wall: time, now: datetime, assumptions: list[Assumption]
    ) -> date:
        """Return the date for "24. desember" with or without a year."""
        today = now.date()

        def invalid() -> TimeParseError:
            year = f" {day.year}" if day.year else ""
            return TimeParseError(
                ParseErrorReason.INVALID_DATE,
                f"{day.day}.{day.month}{year} is not a valid date",
                date=f"{day.day}.{day.month}{year}",
            )

        if day.year is not None:
            try:
                target = date(day.year, day.month, day.day)
            except ValueError:
                raise invalid() from None
            if _passed(_localize(target, wall, now, []), now):
                raise TimeParseError(
                    ParseErrorReason.PAST_DATE,
                    f"{_date_name(target)} {wall:%H:%M} is in the past",
                    date=_date_name(target),
                )
            return target

        for year in range(today.year, today.year + 9):
            try:
                target = date(year, day.month, day.day)
            except ValueError:
                continue
            if not _passed(_localize(target, wall, now, []), now):
                if year != today.year:
                    assumptions.append(Assumption.NEXT_YEAR)
                return target
            if target == today:
                raise TimeParseError(
                    ParseErrorReason.TODAY_PASSED,
                    f"{wall:%H:%M} today has already passed",
                    time=f"{wall:%H:%M}",
                )
        raise invalid()

    @staticmethod
    def weekday_mismatch(target: date, said: int) -> TimeParseError:
        """Return the error for a weekday that does not match the date."""
        actual = WEEKDAY_NAMES_EN[target.weekday()]
        said_name = WEEKDAY_NAMES_EN[said]
        name = _date_name(target)
        return TimeParseError(
            ParseErrorReason.WEEKDAY_MISMATCH,
            f"{name} is a {actual}, not a {said_name}",
            date=name,
            actual=actual,
            said=said_name,
        )
