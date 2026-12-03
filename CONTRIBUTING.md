# Contributing

Thanks for helping. Bug reports, new time-phrase languages and fixes are welcome.

## Development setup

The checks run in a container, so you only need Docker:

```bash
scripts/dev            # Ruff, mypy (strict) and pytest with coverage
scripts/dev test -k nb # pytest with arguments
scripts/dev fmt        # format and auto-fix
scripts/dev hassfest   # Home Assistant's manifest and translation checks
```

Without Docker: Python 3.14.2+, `pip install -r requirements_test.txt`, then
`ruff check`, `mypy` and `pytest`.

Rules:

- No external requirements. Async only, no blocking I/O in the event loop.
- Every user-facing text goes through `custom_components/fuops/translations/en.json`.
  Code holds keys, never English sentences shown in the UI.
- Validation uses `probatio` (Home Assistant's validation engine), not `voluptuous`.
- Coverage stays at 90 % or more; the parser and the scheduler stay near 100 %.
- Update `CHANGELOG.md` under **Unreleased**, and `quality_scale.yaml` when a rule
  changes.

## Add a time-phrase language

Time phrases are parsed by a language plugin in `custom_components/fuops/timeparse/`.
A plugin is pure Python: no Home Assistant imports, no clock reads, no guessing.

1. Copy `timeparse/nb.py` to `timeparse/<language>.py` and implement the
   `TimeParser` protocol from `timeparse/base.py`:
   - `language` (`"de"`), `aliases` (`("de-de", "de-at")`)
   - `parse(text, now, options) -> ParsedTime`, raising `TimeParseError` with a
     `ParseErrorReason` for anything it does not fully understand
   - `delay_trigger_sentences`: conversation-trigger templates for
     "<command> in <delay>", with `{command}` and `{delay}` wildcards
2. Register it in `timeparse/__init__.py`.
3. Add a table of cases in `tests/timeparse/cases_<language>.py`, in the same format
   as `cases_nb.py`: relative delays, clock times, days, dates, years, DST changes
   (spring and autumn), year rollover, leap day, weekday/date mismatch, "today" in
   the past, speech-to-text variants, and the daytime rule on and off.
4. Add the language to the time-phrase section of the README.

Every rule the plugin applies that the user did not say outright is reported as an
`Assumption`, so the voice confirmation can mention it.

## Pull requests

Keep them focused, describe the behaviour change, and make sure the **Validate**
workflow passes.
