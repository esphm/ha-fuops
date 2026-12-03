"""Norwegian (nb) time parser, driven by the table in cases_nb.py."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.fuops.timeparse import (
    ParseErrorReason,
    ParseOptions,
    TimeParseError,
    get_parser,
)

from .cases_nb import CASES, NOW, Case

OSLO = ZoneInfo("Europe/Oslo")


def _now(case: Case) -> datetime:
    return datetime.fromisoformat(case.now).astimezone(OSLO)


@pytest.mark.parametrize("case", CASES, ids=[case.id for case in CASES])
def test_phrase(case: Case) -> None:
    parser = get_parser("nb")
    if isinstance(case.expected, ParseErrorReason):
        with pytest.raises(TimeParseError) as err:
            parser.parse(case.text, _now(case), case.options)
        assert err.value.reason is case.expected, err.value.message
        return

    result = parser.parse(case.text, _now(case), case.options)
    expected = datetime.fromisoformat(case.expected)
    # Compare instants: Python never calls an ambiguous wall time equal across zones.
    assert result.due.timestamp() == expected.timestamp()
    assert result.due.isoformat() == case.expected, "wrong UTC offset or fold"
    assert result.due.tzinfo is OSLO
    assert sorted(result.assumptions) == sorted(case.assumptions)
    if case.kind is not None:
        assert result.kind is case.kind


def test_table_size() -> None:
    assert len(CASES) >= 100
    assert len({(c.text, c.now, c.options) for c in CASES}) == len(CASES)


@pytest.mark.parametrize("language", ["nb", "nb-NO", "nb_NO", "no", "no-NO"])
def test_language_codes(language: str) -> None:
    assert get_parser(language).language == "nb"


def _error(text: str) -> TimeParseError:
    with pytest.raises(TimeParseError) as err:
        get_parser("nb").parse(
            text, datetime.fromisoformat(NOW).astimezone(OSLO), ParseOptions()
        )
    return err.value


def test_weekday_mismatch_names_the_real_weekday() -> None:
    err = _error("fredag 24. desember kl 16")
    assert err.placeholders == {
        "date": "24 December 2026",
        "actual": "Thursday",
        "said": "Friday",
    }
    assert "Thursday" in err.message


def test_unknown_words_are_listed() -> None:
    err = _error("i morgen kl 16 kanskje")
    assert err.placeholders == {"words": "kanskje"}


def test_delay_trigger_sentences_have_wildcards() -> None:
    sentences = get_parser("nb").delay_trigger_sentences
    assert sentences
    for sentence in sentences:
        assert sentence.startswith("{command} om ")


def test_now_must_be_aware() -> None:
    naive = datetime(2026, 12, 3, 15, 44)  # noqa: DTZ001
    with pytest.raises(ValueError, match="timezone-aware"):
        get_parser("nb").parse("kl 16", naive, ParseOptions())
