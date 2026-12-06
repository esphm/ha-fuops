"""Table of Norwegian (nb) time phrases and what they must mean.

Every case runs against Europe/Oslo. ``expected`` is an ISO datetime with its UTC
offset, or the ``ParseErrorReason`` the phrase must be rejected with.
``assumptions`` must match exactly (order does not matter).

Default "now": Thursday 2026-12-03 15:44 (CET, +01:00).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time

from custom_components.fuops.timeparse import (
    Assumption,
    ParseErrorReason as E,
    ParseOptions,
    TimeKind,
)

NOW = "2026-12-03T15:44:00+01:00"
AFTER_MIDNIGHT = "2026-12-04T00:02:00+01:00"

DAY = Assumption.DAYTIME_RULE
POD = Assumption.PART_OF_DAY
TODAY = Assumption.TODAY
TOMORROW = Assumption.TOMORROW
NEXT_WEEK = Assumption.NEXT_WEEK
NEXT_YEAR = Assumption.NEXT_YEAR
GAP = Assumption.DST_GAP
FOLD = Assumption.DST_FOLD
REL = TimeKind.RELATIVE
ABS = TimeKind.ABSOLUTE

RULE_OFF = ParseOptions(daytime_rule=False)
WIDE_WINDOW = ParseOptions(daytime_start=time(1, 0), daytime_end=time(7, 59))


@dataclass(frozen=True)
class Case:
    """One phrase and its meaning."""

    text: str
    expected: str | E
    assumptions: tuple[Assumption, ...] = ()
    kind: TimeKind | None = None
    now: str = NOW
    options: ParseOptions = field(default_factory=ParseOptions)

    @property
    def id(self) -> str:
        """Readable test ID."""
        extra = "" if self.now == NOW else f" @{self.now[:16]}"
        if self.options != ParseOptions():
            extra += " [rule off]" if not self.options.daytime_rule else " [window]"
        return f"{self.text!r}{extra}"


CASES: list[Case] = [
    # --- Relative delays (added in UTC) -------------------------------------
    Case("om 15 minutter", "2026-12-03T15:59:00+01:00", kind=REL),
    Case("om femten minutter", "2026-12-03T15:59:00+01:00", kind=REL),
    Case("Om 15 minutter.", "2026-12-03T15:59:00+01:00", kind=REL),
    Case("om 1 time", "2026-12-03T16:44:00+01:00", kind=REL),
    Case("om en time", "2026-12-03T16:44:00+01:00", kind=REL),
    Case("om én time", "2026-12-03T16:44:00+01:00", kind=REL),
    Case("om et kvarter", "2026-12-03T15:59:00+01:00", kind=REL),
    Case("om ett kvarter", "2026-12-03T15:59:00+01:00", kind=REL),
    Case("om en halvtime", "2026-12-03T16:14:00+01:00", kind=REL),
    Case("om en halv time", "2026-12-03T16:14:00+01:00", kind=REL),
    Case("om tre kvarter", "2026-12-03T16:29:00+01:00", kind=REL),
    Case("om halvannen time", "2026-12-03T17:14:00+01:00", kind=REL),
    Case("om en og en halv time", "2026-12-03T17:14:00+01:00", kind=REL),
    Case("om to og en halv time", "2026-12-03T18:14:00+01:00", kind=REL),
    Case("om 2 timer og 30 minutter", "2026-12-03T18:14:00+01:00", kind=REL),
    Case("om en time og tretti minutter", "2026-12-03T17:14:00+01:00", kind=REL),
    Case("om 1 time og 15 min", "2026-12-03T16:59:00+01:00", kind=REL),
    Case("om en time og et kvarter", "2026-12-03T16:59:00+01:00", kind=REL),
    Case("om 90 minutter", "2026-12-03T17:14:00+01:00", kind=REL),
    Case("om tjuefem minutter", "2026-12-03T16:09:00+01:00", kind=REL),
    Case("om tjue fem minutter", "2026-12-03T16:09:00+01:00", kind=REL),
    Case("om tyve minutter", "2026-12-03T16:04:00+01:00", kind=REL),
    Case("om tredve minutter", "2026-12-03T16:14:00+01:00", kind=REL),
    Case("om førti minutter", "2026-12-03T16:24:00+01:00", kind=REL),
    Case("om femti fem minutter", "2026-12-03T16:39:00+01:00", kind=REL),
    Case("om 5 min", "2026-12-03T15:49:00+01:00", kind=REL),
    Case("om 30 sekunder", "2026-12-03T15:44:30+01:00", kind=REL),
    Case("om 2 dager", "2026-12-05T15:44:00+01:00", kind=REL),
    Case("om ett døgn", "2026-12-04T15:44:00+01:00", kind=REL),
    Case("om en uke", "2026-12-10T15:44:00+01:00", kind=REL),
    Case("om 3 uker", "2026-12-24T15:44:00+01:00", kind=REL),
    Case("om to dager klokka 8", "2026-12-05T08:00:00+01:00", kind=ABS),
    Case("om to dager kl 20", "2026-12-05T20:00:00+01:00", kind=ABS),
    Case("om en dag klokka halv fire", "2026-12-04T15:30:00+01:00", (DAY,)),
    Case("om en time kl 8", E.CONFLICT),
    Case("om 0 minutter", E.INVALID_TIME),
    Case("om minutter", E.UNKNOWN_WORDS),
    Case("om litt", E.UNKNOWN_WORDS),
    # Relative across DST: one real hour, whatever the wall clock does.
    Case(
        "om 1 time",
        "2027-03-28T03:30:00+02:00",
        now="2027-03-28T01:30:00+01:00",
        kind=REL,
    ),
    Case(
        "om 1 time",
        "2027-10-31T02:30:00+01:00",
        now="2027-10-31T02:30:00+02:00",
        kind=REL,
    ),
    Case(
        "om 15 minutter",
        "2027-01-01T00:05:00+01:00",
        now="2026-12-31T23:50:00+01:00",
        kind=REL,
    ),
    # --- Clock time, no day ------------------------------------------------
    Case("kl 16", "2026-12-03T16:00:00+01:00", (TODAY,), kind=ABS),
    Case("klokka 16", "2026-12-03T16:00:00+01:00", (TODAY,)),
    Case("klokken 16:30", "2026-12-03T16:30:00+01:00", (TODAY,)),
    Case("klokke 16", "2026-12-03T16:00:00+01:00", (TODAY,)),
    Case("kl. 16.30", "2026-12-03T16:30:00+01:00", (TODAY,)),
    Case("kl 16 30", "2026-12-03T16:30:00+01:00", (TODAY,)),
    Case("kl16", "2026-12-03T16:00:00+01:00", (TODAY,)),
    Case("kl 1630", "2026-12-03T16:30:00+01:00", (TODAY,)),
    Case("kl seksten", "2026-12-03T16:00:00+01:00", (TODAY,)),
    Case("seksten tretti", "2026-12-03T16:30:00+01:00", (TODAY,)),
    Case("kl 23:59", "2026-12-03T23:59:00+01:00", (TODAY,)),
    Case("kl 15", "2026-12-04T15:00:00+01:00", (TOMORROW,)),
    Case("kl 15:44", "2026-12-04T15:44:00+01:00", (TOMORROW,)),
    Case("halv fire", "2026-12-04T15:30:00+01:00", (DAY, TOMORROW)),
    Case("halv fem", "2026-12-03T16:30:00+01:00", (DAY, TODAY)),
    Case("halv 5", "2026-12-03T16:30:00+01:00", (DAY, TODAY)),
    Case("kvart over fire", "2026-12-03T16:15:00+01:00", (DAY, TODAY)),
    Case("kvart på fem", "2026-12-03T16:45:00+01:00", (DAY, TODAY)),
    Case("fem på halv fem", "2026-12-03T16:25:00+01:00", (DAY, TODAY)),
    Case("fem over halv fem", "2026-12-03T16:35:00+01:00", (DAY, TODAY)),
    Case("ti over fire", "2026-12-03T16:10:00+01:00", (DAY, TODAY)),
    Case("ti på fem", "2026-12-03T16:50:00+01:00", (DAY, TODAY)),
    Case("klokka seks", "2026-12-03T18:00:00+01:00", (DAY, TODAY)),
    Case("kl 6", "2026-12-03T18:00:00+01:00", (DAY, TODAY)),
    Case("kl 1", "2026-12-04T13:00:00+01:00", (DAY, TOMORROW)),
    Case("kl 06", "2026-12-04T06:00:00+01:00", (TOMORROW,)),
    Case("kl 7", "2026-12-04T07:00:00+01:00", (TOMORROW,)),
    Case("kl 12", "2026-12-04T12:00:00+01:00", (TOMORROW,)),
    Case("halv ett", "2026-12-04T12:30:00+01:00", (TOMORROW,)),
    Case("kl 00", "2026-12-04T00:00:00+01:00", (TOMORROW,)),
    Case("midnatt", "2026-12-04T00:00:00+01:00", (TOMORROW,)),
    Case("ved midnatt", "2026-12-04T00:00:00+01:00", (TOMORROW,)),
    Case("midt på dagen", "2026-12-04T12:00:00+01:00", (TOMORROW,)),
    Case("kl 25", E.INVALID_TIME),
    Case("kl 16:75", E.INVALID_TIME),
    Case("kl 16 kl 17", E.CONFLICT),
    # Daytime rule off, or a wider window
    Case("halv fire", "2026-12-04T03:30:00+01:00", (TOMORROW,), options=RULE_OFF),
    Case("halv fem", "2026-12-04T04:30:00+01:00", (TOMORROW,), options=RULE_OFF),
    Case("kl 6", "2026-12-04T06:00:00+01:00", (TOMORROW,), options=RULE_OFF),
    Case("i morgen kl 3", "2026-12-04T03:00:00+01:00", options=RULE_OFF),
    Case("kl 7", "2026-12-03T19:00:00+01:00", (DAY, TODAY), options=WIDE_WINDOW),
    Case("kl 8", "2026-12-04T08:00:00+01:00", (TOMORROW,), options=WIDE_WINDOW),
    # --- Today, tomorrow, the day after --------------------------------------
    Case("i dag kl 16", "2026-12-03T16:00:00+01:00"),
    Case("idag kl 16", "2026-12-03T16:00:00+01:00"),
    Case("i dag kl 15", E.TODAY_PASSED),
    Case("i dag halv fire", E.TODAY_PASSED),
    Case("i morgen kl 16", "2026-12-04T16:00:00+01:00"),
    Case("i morgen klokken halv fire", "2026-12-04T15:30:00+01:00", (DAY,)),
    Case("imorgen kl 8", "2026-12-04T08:00:00+01:00"),
    Case("i morra halv fire", "2026-12-04T15:30:00+01:00", (DAY,)),
    Case("i morn kl 7", "2026-12-04T07:00:00+01:00"),
    Case("i mårra kl 9", "2026-12-04T09:00:00+01:00"),
    Case("i morgen kl. 8.00", "2026-12-04T08:00:00+01:00"),
    Case("kl 16 i morgen", "2026-12-04T16:00:00+01:00"),
    Case("i overmorgen kl 10", "2026-12-05T10:00:00+01:00"),
    Case("iovermorgen kl 10", "2026-12-05T10:00:00+01:00"),
    Case("i morgen", E.NO_TIME),
    Case("i dag i morgen kl 8", E.CONFLICT),
    Case("i morgen midnatt", E.CONFLICT),
    # Part of day
    Case("i morgen tidlig kl 6", "2026-12-04T06:00:00+01:00", (POD,)),
    Case("i morgen om morgenen kl 6", "2026-12-04T06:00:00+01:00", (POD,)),
    Case("i morgen formiddag kl 10", "2026-12-04T10:00:00+01:00", (POD,)),
    Case("i morgen ettermiddag kl 3", "2026-12-04T15:00:00+01:00", (POD,)),
    Case("i ettermiddag kl 5", "2026-12-03T17:00:00+01:00", (POD,)),
    Case("i kveld kl 8", "2026-12-03T20:00:00+01:00", (POD,)),
    Case("ikveld kl 8", "2026-12-03T20:00:00+01:00", (POD,)),
    Case("i kveld halv ni", "2026-12-03T20:30:00+01:00", (POD,)),
    Case("i kveld kl 20", "2026-12-03T20:00:00+01:00"),
    Case("i natt kl 3", "2026-12-04T03:00:00+01:00", (POD,)),
    Case("i natt kl 1", "2026-12-04T01:00:00+01:00", (POD,)),
    Case("i natt kl 11", "2026-12-03T23:00:00+01:00", (POD,)),
    Case("kl 6 om kvelden", "2026-12-03T18:00:00+01:00", (POD, TODAY)),
    # --- Weekdays (now is a Thursday) -----------------------------------------
    Case("på fredag kl 16", "2026-12-04T16:00:00+01:00"),
    Case("fredag kl 16", "2026-12-04T16:00:00+01:00"),
    Case("kl 16 på fredag", "2026-12-04T16:00:00+01:00"),
    Case("på torsdag kl 16", "2026-12-03T16:00:00+01:00"),
    Case("på torsdag kl 15", "2026-12-10T15:00:00+01:00", (NEXT_WEEK,)),
    Case("på onsdag halv fire", "2026-12-09T15:30:00+01:00", (DAY,)),
    Case("på søndag kl 12", "2026-12-06T12:00:00+01:00"),
    Case("neste fredag kl 16", "2026-12-11T16:00:00+01:00"),
    Case("neste mandag kl 8", "2026-12-07T08:00:00+01:00"),
    Case("neste torsdag kl 16", "2026-12-10T16:00:00+01:00"),
    Case("førstkommende fredag kl 16", "2026-12-04T16:00:00+01:00"),
    Case("i morgen fredag kl 16", "2026-12-04T16:00:00+01:00"),
    Case("i morgen lørdag kl 16", E.WEEKDAY_MISMATCH),
    Case("på lørdag", E.NO_TIME),
    Case("lørdag og søndag kl 8", E.CONFLICT),
    # --- Dates ------------------------------------------------------------
    Case("på torsdag 24. desember klokken 16", "2026-12-24T16:00:00+01:00"),
    Case("torsdag den 24. desember kl 16", "2026-12-24T16:00:00+01:00"),
    Case("24. desember kl 16", "2026-12-24T16:00:00+01:00"),
    Case("24 desember kl 16", "2026-12-24T16:00:00+01:00"),
    Case("24 des kl 16", "2026-12-24T16:00:00+01:00"),
    Case("24. des. kl 16", "2026-12-24T16:00:00+01:00"),
    Case("24. desember 16", "2026-12-24T16:00:00+01:00"),
    Case("den tjuefjerde desember klokka fire", "2026-12-24T16:00:00+01:00", (DAY,)),
    Case("tjue fjerde desember kl 16", "2026-12-24T16:00:00+01:00"),
    Case("24.12 kl 16", "2026-12-24T16:00:00+01:00"),
    Case("24/12 kl 16", "2026-12-24T16:00:00+01:00"),
    Case("24.12.2027 kl 16", "2027-12-24T16:00:00+01:00"),
    Case("24. desember 2027 kl 16", "2027-12-24T16:00:00+01:00"),
    Case("søndag 6. desember kl 12", "2026-12-06T12:00:00+01:00"),
    Case("fredag 24. desember kl 16", E.WEEKDAY_MISMATCH),
    Case("24. desember", E.DATE_WITHOUT_TIME),
    Case("3. desember kl 16", "2026-12-03T16:00:00+01:00"),
    Case("3. desember kl 15", E.TODAY_PASSED),
    Case("2. desember kl 16", "2027-12-02T16:00:00+01:00", (NEXT_YEAR,)),
    Case("1. januar kl 12", "2027-01-01T12:00:00+01:00", (NEXT_YEAR,)),
    Case("24. desember 2025 kl 16", E.PAST_DATE),
    Case("31. april kl 12", E.INVALID_DATE),
    Case("10.05", E.DATE_WITHOUT_TIME),
    Case("i morgen 24. desember kl 16", E.CONFLICT),
    Case("julaften kl 16", E.UNKNOWN_WORDS),
    # Leap day
    Case("29. februar kl 12", "2028-02-29T12:00:00+01:00", (NEXT_YEAR,)),
    Case("29. februar 2028 kl 12", "2028-02-29T12:00:00+01:00"),
    Case("29. februar 2027 kl 12", E.INVALID_DATE),
    Case(
        "29. februar kl 12",
        "2028-02-29T12:00:00+01:00",
        now="2028-02-28T09:00:00+01:00",
    ),
    # Year rollover
    Case("i morgen kl 8", "2027-01-01T08:00:00+01:00", now="2026-12-31T23:50:00+01:00"),
    Case(
        "kl 23:55",
        "2026-12-31T23:55:00+01:00",
        (TODAY,),
        now="2026-12-31T23:50:00+01:00",
    ),
    Case(
        "kl 23:45",
        "2027-01-01T23:45:00+01:00",
        (TOMORROW,),
        now="2026-12-31T23:50:00+01:00",
    ),
    Case(
        "på fredag kl 9", "2027-01-01T09:00:00+01:00", now="2026-12-31T23:50:00+01:00"
    ),
    # --- DST: wall times that do not exist, or happen twice ------------------------
    Case(
        "i morgen kl 02:30",
        "2027-03-28T03:00:00+02:00",
        (GAP,),
        now="2027-03-27T12:00:00+01:00",
    ),
    Case(
        "i morgen kl 03:00",
        "2027-03-28T03:00:00+02:00",
        now="2027-03-27T12:00:00+01:00",
    ),
    Case(
        "i morgen kl 01:59",
        "2027-03-28T01:59:00+01:00",
        now="2027-03-27T12:00:00+01:00",
    ),
    Case("28. mars 2027 kl 02:15", "2027-03-28T03:00:00+02:00", (GAP,)),
    Case(
        "i morgen kl 02:30",
        "2027-10-31T02:30:00+02:00",
        (FOLD,),
        now="2027-10-30T12:00:00+02:00",
    ),
    Case(
        "i morgen kl 03:30",
        "2027-10-31T03:30:00+01:00",
        now="2027-10-30T12:00:00+02:00",
    ),
    Case(
        "i morgen kl 12", "2027-03-28T12:00:00+02:00", now="2027-03-27T12:00:00+01:00"
    ),
    # --- ISO 8601 (automations and action calls) ------------------------------
    Case("2026-12-24T16:00:00", "2026-12-24T16:00:00+01:00", kind=ABS),
    Case("2026-12-24 16:00", "2026-12-24T16:00:00+01:00"),
    Case("2026-12-24T15:00:00+00:00", "2026-12-24T16:00:00+01:00"),
    Case("2027-03-28T02:30:00", "2027-03-28T03:00:00+02:00", (GAP,)),
    Case("2025-01-01T00:00:00", E.PAST_DATE),
    # --- Never guess ---------------------------------------------------------
    Case("", E.EMPTY),
    Case("   ", E.EMPTY),
    Case("snart", E.UNKNOWN_WORDS),
    Case("i morgen kl 16 kanskje", E.UNKNOWN_WORDS),
    Case("halv", E.UNKNOWN_WORDS),
    Case("den 24.", E.UNKNOWN_WORDS),
    Case("om morgenen", E.NO_TIME),
    Case("2027 kl 16", E.UNKNOWN_WORDS),
    Case("om en time og", E.UNKNOWN_WORDS),
    Case("i morgen kl", E.UNKNOWN_WORDS),
    Case("om 5", E.UNKNOWN_WORDS),
    Case("om 1 time om 2 timer", E.CONFLICT),
    Case("i kveld om morgenen kl 8", E.CONFLICT),
    Case("kvart over", E.UNKNOWN_WORDS),
    Case("fem over", E.UNKNOWN_WORDS),
    Case("halv tretti", E.INVALID_TIME),
    Case("i ettermiddag kl 2", E.TODAY_PASSED),
    Case("2026-13-45T10:00", E.INVALID_DATE),
    # --- Just after midnight (Friday 2026-12-04 00:02) ---------------------------
    Case("om 1 time", "2026-12-04T01:02:00+01:00", kind=REL, now=AFTER_MIDNIGHT),
    Case("om et kvarter", "2026-12-04T00:17:00+01:00", kind=REL, now=AFTER_MIDNIGHT),
    Case("fredag kl 16", "2026-12-04T16:00:00+01:00", now=AFTER_MIDNIGHT),
    Case("førstkommende fredag kl 16", "2026-12-04T16:00:00+01:00", now=AFTER_MIDNIGHT),
    Case("neste fredag kl 16", "2026-12-11T16:00:00+01:00", now=AFTER_MIDNIGHT),
    Case("i dag kl 16", "2026-12-04T16:00:00+01:00", now=AFTER_MIDNIGHT),
    Case("i morgen kl 8", "2026-12-05T08:00:00+01:00", now=AFTER_MIDNIGHT),
    Case("halv fire", "2026-12-04T15:30:00+01:00", (DAY, TODAY), now=AFTER_MIDNIGHT),
    Case("i natt kl 3", "2026-12-04T03:00:00+01:00", (POD,), now=AFTER_MIDNIGHT),
    Case("midnatt", "2026-12-05T00:00:00+01:00", (TOMORROW,), now=AFTER_MIDNIGHT),
    Case("i natt kl 3", E.TODAY_PASSED, now="2026-12-04T04:00:00+01:00"),
    Case("i natt kl 11", "2026-12-04T23:00:00+01:00", (POD,), now=AFTER_MIDNIGHT),
    # --- Fixed in the v0.2.1 review ---------------------------------------------
    Case("kl 12 i kveld", "2026-12-04T00:00:00+01:00", (POD,)),
    Case("kvart over tolv i kveld", "2026-12-04T00:15:00+01:00", (POD,)),
    Case("kl 7 på ettermiddagen", "2026-12-03T19:00:00+01:00", (POD, TODAY)),
    Case("kl 8 i natt", E.CONFLICT),
    Case("kl 1 på formiddagen", E.CONFLICT),
    Case("Klokka 8.", "2026-12-04T08:00:00+01:00", (TOMORROW,)),
    Case("i morgen klokka 8.", "2026-12-04T08:00:00+01:00"),
    Case("halv 8.", "2026-12-04T07:30:00+01:00", (TOMORROW,)),
    Case("på fredag kl 16.", "2026-12-04T16:00:00+01:00"),
    Case("om 99999999 dager", E.INVALID_TIME),
    Case("om fem og tjue minutter", "2026-12-03T16:09:00+01:00", kind=REL),
    Case("kl 8 og 30", "2026-12-04T08:30:00+01:00", (TOMORROW,)),
    Case("om 2 timer og 30", E.UNKNOWN_WORDS),
    Case("om 2,5 timer", "2026-12-03T18:14:00+01:00", kind=REL),
    Case("i formiddag kl 11", "2026-12-04T11:00:00+01:00", (POD,), now=AFTER_MIDNIGHT),
    Case("i morgen kveld kl 8", "2026-12-04T20:00:00+01:00", (POD,)),
    Case("i morgen kveld kl 12", "2026-12-05T00:00:00+01:00", (POD,)),
    Case("fredag kveld kl 8", "2026-12-04T20:00:00+01:00", (POD,)),
    Case("lørdag morgen kl 9", "2026-12-05T09:00:00+01:00", (POD,)),
    Case("tidlig i morgen kl 6", "2026-12-04T06:00:00+01:00", (POD,)),
    Case("midnatt i kveld", "2026-12-04T00:00:00+01:00", (TOMORROW,)),
    Case("i kveld ved midnatt", "2026-12-04T00:00:00+01:00", (TOMORROW,)),
    Case("kl 130", "2026-12-04T13:30:00+01:00", (DAY, TOMORROW)),
    Case("kl 0130", "2026-12-04T01:30:00+01:00", (TOMORROW,)),
    Case("«om 5 minutter»", "2026-12-03T15:49:00+01:00", kind=REL),
    Case("1.1.9999 kl 12", E.UNKNOWN_WORDS),
    Case(
        "kl 02:50",
        "2027-10-31T02:50:00+01:00",
        (TODAY,),
        now="2027-10-31T02:40:00+01:00",
    ),
    # --- More forms that must work ----------------------------------------------
    Case("tredje desember kl 16", "2026-12-03T16:00:00+01:00"),
    Case("tjuende desember kl 16", "2026-12-20T16:00:00+01:00"),
    Case("i morgen 16.30", "2026-12-04T16:30:00+01:00"),
    Case("i natt kl 12", "2026-12-04T00:00:00+01:00", (POD,)),
    Case("kvart over tolv", "2026-12-04T12:15:00+01:00", (TOMORROW,)),
    Case("i morgen kvart på ett", "2026-12-04T12:45:00+01:00"),
    Case("om halvannet døgn", "2026-12-05T03:44:00+01:00", kind=REL),
]
