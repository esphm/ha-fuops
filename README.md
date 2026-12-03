<p align="center"><img src="https://raw.githubusercontent.com/esphm/ha-fuops/main/custom_components/fuops/brand/logo@2x.png" alt="FUOPS" height="96"></p>

# FUOPS – Planned Actions

[![Validate](https://github.com/esphm/ha-fuops/actions/workflows/validate.yml/badge.svg)](https://github.com/esphm/ha-fuops/actions/workflows/validate.yml)
[![GitHub release](https://img.shields.io/github/v/release/esphm/ha-fuops)](https://github.com/esphm/ha-fuops/releases)

Schedule any Home Assistant action for a future time, by voice:

> *"Slå på varmepumpa på torsdag 24. desember klokken 16"*
> *"Slå på gjestemodus i morgen klokken halv fire"*
> *"Slå på oppvarming i bilen om 1 time"*

Every plan is fully checked when you ask for it, survives restarts, and reports
its result as a persistent notification.

Time phrases are understood in **Norwegian Bokmål** for now. The integration
itself, its texts and its tools are in English, and other languages can be added
([how](CONTRIBUTING.md#add-a-time-phrase-language)).

## Features

- **Any action, checked up front.** Any action that targets entities can be
  planned: lights, climate, covers, selects, numbers, scripts, buttons and more.
  When you ask, FUOPS checks the time, that the action exists, that it fits the
  target (using Home Assistant's own action definitions), that the data passes
  the action's own schema, and that values fit the device (for example
  `hvac_mode` is one of its `hvac_modes`, a temperature is inside its range).
  Nothing that would fail is saved.
- **Any time ahead.** Minutes, hours, days, weekdays, dates and years. No maximum.
- **Safe across restarts.** Plans are written to disk on every change. A plan
  runs at most once: if Home Assistant stops while one is running, it is reported
  as *result unknown* and never run again. Plans that were due while Home
  Assistant was down still run within a grace period, or are reported as missed.
- **Checks the result** where it can (did the heater actually turn on?), and
  retries on failure (by default after 1, 5 and 15 minutes).
- **One notification per plan,** updated in place: done, failed and retrying,
  missed, or result unknown.
- **Calendar.** Plans show up in their own calendar, or in a calendar you already
  have. Delete the event to cancel the plan.
- **Voice tools for any AI agent** that uses Home Assistant's Assist API. Only
  entities exposed to Assist can be planned by voice; actions can use any entity
  the calling user may control.
- Follows entity renames, raises a Repairs issue when a planned entity is removed,
  logbook entries, diagnostics.

<!-- ha-marketplace:exclude-start -->
## Installation

Requires Home Assistant 2026.12 or newer.

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=esphm&repository=ha-fuops&category=integration)

Or add it by hand:

1. Go to **Settings** → **Marketplace** → **Add from link** (connect GitHub when asked).
2. Enter `esphm/ha-fuops` and select **Add**.
3. Open the repository and select **Install**. No restart is needed for a first install.
<!-- ha-marketplace:exclude-end -->

## Setup

[![Open your Home Assistant instance and start setting up FUOPS.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=fuops)

**Settings** → **Devices & services** → **Add integration** → **FUOPS – Planned Actions**.
Choose where plans are shown:

| Choice | What happens |
|---|---|
| **Create a FUOPS calendar** | A new calendar with the name you pick (default *Planned actions*). Only FUOPS writes to it. Deleting an event cancels the plan. Finished plans stay visible as history, with ✓, ✗ or *Missed:* in front. |
| **Use a calendar I already have** | Any calendar that can create and delete events (local calendar, Google, CalDAV …). FUOPS adds an event per plan, marks it when finished (if the calendar can edit events) and deletes it when the plan is cancelled. Deleting the event yourself cancels the plan, but only after two checks five minutes apart, and only when the calendar could be read. Moving the event does **not** change the plan's time; you get a notification instead. |

You can change this later with **Reconfigure**.

### Options

| Option | Default | Meaning |
|---|---|---|
| Retries | 3 | How many times a failed action is tried again. 0 turns retries off. |
| Wait before each retry | 1, 5, 15 min | The last value is used for further retries. |
| Grace period after a restart | 5 min | A plan that was due while Home Assistant was stopped still runs if Home Assistant is back within this time; later than that it is reported as missed. |
| Time to confirm the result | 30 s | How long FUOPS waits for the device to show the result. |
| Keep finished plans | 30 days | History in the calendar and in diagnostics. |
| Daytime rule | on, 01:00–06:59 | An hour said in 12-hour form inside the window moves to the afternoon: *halv fire* → 15:30, *klokka seks* → 18:00. Turn off to use times exactly as said. |
| Blocked actions | `lock.*`, `alarm_control_panel.alarm_disarm` | Actions that can never be planned. Patterns are allowed. |
| Send delayed voice commands to the AI agent | on | See [Voice](#voice). |

Actions that do not target entities (like `notify.*`, `shell_command.*`, or
anything in the `homeassistant` domain) can never be planned.

## Voice

FUOPS adds three tools to the **Assist** API ("Device control"), so any
conversation agent that has it enabled can use them, with no extra setup:

| Tool | What it does |
|---|---|
| `fuops__schedule` | Plans an action. The agent passes your time words unchanged (`when`), the action and the target. FUOPS reads the time itself; the agent never does date arithmetic. |
| `fuops__list` | Lists planned actions, optionally for a device or area. |
| `fuops__cancel` | Cancels one plan. If several match, nothing is cancelled and the agent asks which one. |

FUOPS also adds one line to the agent's instructions: use `fuops__schedule` for
every delayed or future request, never calculate times, and never use Home
Assistant's built-in *schedule command* or timers to run commands later. If your
agent still picks the built-in tool, add this to its instructions:

```text
For any request to do something later or at a future time, always use
fuops__schedule and pass the user's time words unchanged. Never use
intent__schedule_command or timers to run commands later.
```

**"Prefer handling commands locally".** With this pipeline setting, Home
Assistant's built-in timer intent takes phrases like *"slå på varmepumpa om 15
minutter"* before the AI agent sees them, and keeps the command in memory only.
FUOPS' option *Send delayed voice commands to the AI agent* (on by default) catches
these phrases first and passes them to the pipeline's AI agent, which then plans
them with FUOPS. Pipelines that use the built-in agent (no AI) keep the built-in
timer. Phrases with a day or a clock time ("i morgen klokka halv fire") always
reach the AI agent.

Examples (Norwegian):

| You say | FUOPS plans |
|---|---|
| Slå på varmepumpa om 15 minutter | `climate.turn_on` in 15 minutes |
| Sett varmepumpa til 22 grader i morgen klokka sju | `climate.set_temperature` 22 °C, tomorrow 07:00 |
| Slå av lyset i stua klokka elleve i kveld | `light.turn_off` for the area, today 23:00 |
| Rullegardinene opp på lørdag kvart over åtte | `cover.open_cover`, Saturday 08:15 |
| Hva er planlagt? / Avlys varmepumpa i morgen | `fuops__list` / `fuops__cancel` |

Make sure the devices are **exposed** to Assist (**Settings** → **Voice
assistants** → **Expose**); aliases work the same as for direct voice control.

## Time phrases (Norwegian Bokmål)

| Kind | Examples |
|---|---|
| Delay | `om 15 minutter`, `om et kvarter`, `om en halvtime`, `om tre kvarter`, `om halvannen time`, `om to og en halv time`, `om 1 time og 15 min`, `om 2 dager`, `om en uke` |
| Delay with time | `om to dager klokka 8` |
| Clock | `kl 16`, `klokka 16:30`, `16.30`, `seksten tretti`, `halv fire`, `kvart over/på fire`, `ti på fem`, `fem på halv fem`, `midnatt`, `midt på dagen` |
| Day | `i dag`, `i morgen` (`imorgen`, `i morra`, `i mårra`), `i overmorgen`, `på fredag`, `førstkommende fredag`, `neste fredag` |
| Part of day | `i kveld`, `i natt`, `i morgen tidlig`, `om morgenen`, `formiddag`, `ettermiddag`, `om kvelden` |
| Date | `24. desember`, `den tjuefjerde desember`, `24.12`, `24/12`, `24. des 2027` |
| Machine time | ISO 8601, like `2026-12-24T16:00` (for automations) |

Rules:

- No day given: today if the time is still ahead, otherwise tomorrow.
- A weekday: the next one, today included if the time is ahead. `neste fredag` is
  Friday in the next calendar week.
- A date without a year: its next occurrence. 29 February finds the next leap year.
- Delays are exact (`om 2 dager` is 48 hours, also across a DST change). With a
  clock time the wall time is kept.
- Clocks springing forward: a time that does not exist moves to the next valid
  minute (02:30 → 03:00). Clocks falling back: the first 02:30 is used. The
  confirmation mentions it.
- Rejected, never guessed: unknown words, a weekday that does not match the date
  ("24. desember 2026 is a Thursday, not a Friday"), *i dag* with a time that has
  passed, a past date, a date without a time, two different times.

Try any phrase with **Developer tools** → **Actions** → `fuops.parse_time`.

## Actions

| Action | Response | Use |
|---|---|---|
| `fuops.schedule` | the plan | Plan an action. Any entity the calling user may control; `target` can be entities, devices, areas, floors or labels. |
| `fuops.cancel` | the cancelled plans | Cancel by `plan_id`, or every active plan for an `entity_id`. |
| `fuops.list` | active plans | Optionally for one entity. |
| `fuops.parse_time` | the time | Shows what a phrase means, plans nothing. |
| `fuops.run_now` | the plan | Runs an active plan now, for testing. |

A dashboard button that plans "guest mode on tomorrow at 15:30":

```yaml
action: fuops.schedule
target:
  entity_id: input_select.house_mode
data:
  when: "i morgen klokka halv fire"
  language: nb
  action: input_select.select_option
  data:
    option: Guest
```

The response has `plan_id`, `due`, `due_text`, `summary`, `assumptions` (like
`daytime_rule`), `warnings` (like "the device is unavailable right now") and other
active plans for the same entities. A rejected request raises an error with a
clear message, and nothing is saved.

## Entities

| Entity | |
|---|---|
| `calendar.fuops_planned_actions` | The FUOPS calendar (when chosen in setup). |
| `sensor.fuops_active_plans` | Number of active plans; attribute `plans` lists the next 20. |
| `sensor.fuops_next_plan` | When the next plan runs; attribute `summary`. |

The event `fuops_plan` fires on every state change of a plan (`plan_id`, `state`,
`action`, `entity_ids`, `summary`, `due`, `reason`), for the logbook and for your
own automations.

## How it works

A plan goes `scheduled` → `running` → `succeeded`, or `retry_wait` → … →
`failed`. It can also end as `missed`, `cancelled` or `unknown`. Each change is
written to `.storage/fuops.plans` before anything else happens. The action runs as
the user who planned it (voice satellites run without a user, like any voice
command). After the action, FUOPS waits for the device to show the result:
`turn_on` → not off, `turn_off` → off, `select_option` → the option,
`set_temperature` → the temperature, and so on. Buttons, scripts, scenes and
automations count as done when the call returns; they are only retried after an
error, never after a missing result.

## Limitations

- Time phrases: Norwegian Bokmål only in this version.
- One-off plans only: no repeating plans and no conditions ("only if nobody is home").
- To change a plan's time, cancel it and plan it again.
- Voice can only plan, list and cancel plans for entities exposed to Assist.
- A plan made by voice on a satellite runs without a user, like the voice command
  itself would.
- Holiday names (`julaften`, `17. mai`) are not understood yet.
- Notifications are Home Assistant persistent notifications only; use the
  `fuops_plan` event for anything else.

## Troubleshooting

- **The agent says it cannot plan, or uses a timer:** check that the agent has
  *Assist* enabled, and add the instruction line from [Voice](#voice).
- **"om 15 minutter" starts a timer instead:** turn on *Send delayed voice
  commands to the AI agent* in the options, or turn off *prefer handling commands
  locally* in the pipeline.
- **A phrase is rejected:** try it with `fuops.parse_time`; the error says which
  words were not understood.
- **No exposed device matched:** expose the device to Assist, or add an alias.
- **Logs:** on the integration page, ⋮ → **Enable debug logging**, reproduce the
  problem, then **Disable debug logging** to download the log.
- **Diagnostics:** the integration page → ⋮ → **Download diagnostics** (who asked
  and what was said are removed). Attach it to [bug reports](https://github.com/esphm/ha-fuops/issues).

## Removal

**Settings** → **Devices & services** → **FUOPS – Planned Actions** → ⋮ →
**Delete**. Active plans are discarded with their notifications. Then remove the
repository in the Marketplace. Events in a mirrored calendar stay there; delete
them in that calendar if you like.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md), including how to add a time-phrase
language. Security issues: [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
