"""Language plugin registry."""

import pytest

from custom_components.fuops.timeparse import (
    ParseErrorReason,
    TimeParseError,
    get_parser,
    supported_languages,
)


@pytest.mark.parametrize("language", ["de", "en-US", "nn", ""])
def test_unsupported_language(language: str) -> None:
    with pytest.raises(TimeParseError) as err:
        get_parser(language)
    assert err.value.reason is ParseErrorReason.UNSUPPORTED_LANGUAGE
    assert err.value.placeholders == {"language": language}


def test_supported_languages() -> None:
    assert supported_languages() == ["nb"]
