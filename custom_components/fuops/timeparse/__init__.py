"""Time phrase parsing, one plugin per language."""

from __future__ import annotations

from .base import (
    Assumption,
    ParsedTime,
    ParseErrorReason,
    ParseOptions,
    TimeKind,
    TimeParseError,
    TimeParser,
)
from .nb import NorwegianParser

__all__ = [
    "Assumption",
    "ParseErrorReason",
    "ParseOptions",
    "ParsedTime",
    "TimeKind",
    "TimeParseError",
    "TimeParser",
    "get_parser",
    "supported_languages",
]

_PARSERS: dict[str, TimeParser] = {}


def _register(parser: TimeParser) -> None:
    for code in (parser.language, *parser.aliases):
        _PARSERS[code] = parser


_register(NorwegianParser())


def supported_languages() -> list[str]:
    """Return the base language codes that have a plugin."""
    return sorted({parser.language for parser in _PARSERS.values()})


def get_parser(language: str) -> TimeParser:
    """Return the plugin for a language code like "nb", "nb-NO" or "no"."""
    code = language.strip().lower().replace("_", "-")
    if (parser := _PARSERS.get(code)) or (
        parser := _PARSERS.get(code.partition("-")[0])
    ):
        return parser
    raise TimeParseError(
        ParseErrorReason.UNSUPPORTED_LANGUAGE,
        f"FUOPS cannot parse times in {language} yet",
        language=language,
    )
