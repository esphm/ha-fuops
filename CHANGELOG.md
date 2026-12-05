# Changelog

All notable changes to this project are documented in this file. The project uses
[semantic versions](https://semver.org/).

## [Unreleased]

## [0.2.0] - 2026-12-05

### Added

- Reminders: `fuops__remind` voice tool and `fuops.remind` action, with the same
  time phrases as planned actions. Reminders are sent to *reminder receivers*
  (new subentries: a notify entity, a notify action like the companion app, or
  your own script), chosen by name, by the person asking, by the device asked
  on, or the default. No notification when sent; a persistent notification only
  when a reminder fails or is missed. Own grace period after a restart (default
  30 minutes); a late reminder says it was delayed.
- `fuops__cancel` can cancel a reminder by its words; `fuops__list` lists
  reminders too. Reminders show in the calendar with 🔔.

### Changed

- Plan store 1.2: plans have a `kind` (`action` or `reminder`). Plans from 0.1
  are migrated automatically.

## [0.1.0] - 2026-12-04

First release.

### Added

- Norwegian (nb) time parser with a table of 200+ cases (DST, year rollover,
  leap day, weekday/date checks, speech-to-text variants, daytime rule).
- Plans: versioned store written on every change, timers rebuilt at startup,
  grace period, `running` → `unknown` after a restart (a plan runs at most once).
- Checks when a plan is made: action exists, is allowed and targets entities, the
  target fits the action's filter, the data passes the action's own schema, and
  options and ranges fit the entity's current capabilities. Blocked-actions list.
- Running as the requesting user, result check (default 30 s), retries (default
  1, 5 and 15 minutes), one persistent notification per plan, logbook events.
- Actions `fuops.schedule`, `fuops.cancel`, `fuops.list`, `fuops.parse_time` and
  `fuops.run_now`; sensors for active plans and the next plan.
- Own calendar (deleting an event cancels the plan) or mirroring into an
  existing calendar with a two-check safeguard.
- Plans follow entity renames; a removed entity raises a Repairs issue that can
  cancel the plan. Diagnostics with redacted plans.
- Setup, reconfigure and options flows.
- Voice tools `fuops__schedule`, `fuops__list` and `fuops__cancel` for any
  conversation agent with the Assist API, plus a prompt line that sends every
  delayed or future request to FUOPS. Only entities exposed to Assist can be
  planned, listed or cancelled by voice.
- Option (default on) that sends "<command> om <delay>" requests to the AI agent
  when the pipeline prefers local commands, instead of Home Assistant's built-in
  timer. Pipelines with the built-in agent keep the built-in timer.
- Brand icon and logo (`brand/`), rendered from `brand-src/` with
  `scripts/render-brand.py`.

[Unreleased]: https://github.com/esphm/ha-fuops/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/esphm/ha-fuops/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/esphm/ha-fuops/releases/tag/v0.1.0
