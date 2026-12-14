# Changelog

All notable changes to this project are documented in this file. The project uses
[semantic versions](https://semver.org/).

## [Unreleased]

## [0.3.0] - 2026-12-14

### Added

- **To-do list `todo.fuops_reminders`** with every reminder. Add an item with a
  due date and time to plan a reminder ("Kari: …" sends it to Kari; the
  description is the message). Change the time to move it, rename it to change
  the text, tick it off or delete it to cancel it. Sent and ended reminders are
  completed items.
- **For a while:** `fuops.schedule` and `fuops__schedule` take a `duration`
  ("to timer", or 02:00:00). The action is undone afterwards: on/off and
  open/close get the opposite action, and an option, mode, number or temperature
  is put back as it was. Without `when`, the first step runs now.
- **Person reminders:** `fuops.remind` and `fuops__remind` take `person`,
  `event` (`arrive`/`leave`), `zone` (default home) and `until` instead of
  `when`: "minn meg på pakken når jeg kommer hjem".

### Changed

- The plan store is version 1.3 (new optional fields; older stores load as
  before). A test now loads a store written by v0.2.1.
- `when` is optional in `fuops.schedule` (with a `duration`) and in
  `fuops.remind` (for person reminders).

## [0.2.1] - 2026-12-06

Fixes from a full review. No changes needed after updating.

### Fixed

- Action data can no longer widen the target: `area_id`, `device_id`, `floor_id`,
  `label_id` and `exclude` inside `data` are rejected, like `entity_id`. Before,
  they could reach entities that are not exposed to Assist or that the user may
  not control.
- Changing the mirrored calendar no longer cancels every active plan. Active plans
  get a new event in the chosen calendar; events in the old one stay there.
- An entity that is removed and added back with the same entity ID is found
  again, and its Repairs issue is closed. A reminder receiver added back with the
  same name is found again.
- A plan is checked against the blocked-actions list again when it runs.
- An unexpected error during a run ends the plan as failed with a notification,
  instead of leaving it "running" until the next restart.
- A plan cancelled while a retry was being saved no longer shows "retrying".
- Reloading FUOPS (for example after changing options) waits for a running plan
  to finish instead of cutting it off, which left it "unknown".
- A missing permission or a removed user is no longer retried.
- The calendar mirror check survives a plan that starts running during the
  check, finds moved events up to 7 days away, and cleans up its memory.
- The "Planned by" line in calendar events was always empty.
- Time phrases:
  - Part-of-day words now always give the right half of the day:
    `kl 12 i kveld` is midnight, `kl 7 på ettermiddagen` is 19:00.
  - A time that does not fit the part of day (`kl 8 i natt`) is rejected.
  - A final full stop from speech-to-text is accepted (`Klokka 8.`).
  - Very large delays give an error instead of a crash.
  - During the DST fall-back night, a time in the second pass of the repeated
    hour is no longer treated as passed.
- The routing of delayed commands to the built-in agent never answers with
  silence.

### Added

- Time phrases: `i formiddag`, `i morgen kveld`, `fredag kveld`, `lørdag
  morgen`, `tidlig i morgen`, `midnatt i kveld`, `kl 8 og 30`, `om fem og tjue
  minutter` (old-style numbers), `om 2,5 timer`, and quoted phrases.
- `fuops.cancel` and `fuops.run_now` check that the user may change the plan (an
  administrator, the person who made it, or someone who may control all its
  entities).
- Plans made by voice check the user's permissions when they are made, not only
  when they run.
- The `fuops_plan` event has `kind` and `receiver`. Reminders have their own
  "event moved" text and Repairs issue. Icon for `fuops.remind`.
- Reasons and errors in notifications and the logbook are translated.

### Changed

- Examples and tests use neutral names.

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

[Unreleased]: https://github.com/esphm/ha-fuops/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/esphm/ha-fuops/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/esphm/ha-fuops/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/esphm/ha-fuops/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/esphm/ha-fuops/releases/tag/v0.1.0
