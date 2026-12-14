<p align="center"><img src="https://raw.githubusercontent.com/esphm/ha-fuops/main/custom_components/fuops/brand/logo@2x.png" alt="FUOPS" height="96"></p>

# FUOPS – Planned Actions

[![Validate](https://github.com/esphm/ha-fuops/actions/workflows/validate.yml/badge.svg)](https://github.com/esphm/ha-fuops/actions/workflows/validate.yml)
[![GitHub release](https://img.shields.io/github/v/release/esphm/ha-fuops)](https://github.com/esphm/ha-fuops/releases)

Schedule any Home Assistant action for a future time, by voice:

> *"Slå på varmepumpa på torsdag 24. desember klokken 16"*
> *"Slå på gjestemodus i morgen klokken halv fire"*
> *"Slå på oppvarming i bilen om 1 time"*

Or a reminder, sent to a phone, ntfy or your own script:

> *"Minn meg på å ta ut søppelet i morgen klokka åtte"*
> *"Påminnelse om tannlegen på fredag klokka ni"*

Every plan is fully checked when you ask for it, survives restarts, and reports
problems as a persistent notification.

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
  missed, or result unknown. Reminders only get one when something goes wrong.
- **Reminders** with the same time phrases, sent to *reminder receivers*: the
  companion app, ntfy, any notify entity or action, or your own script. Reminders
  survive restarts too; one that was due while Home Assistant was down is still
  sent, marked as delayed, within its own grace period.
- **For a while.** "Slå på varmeovnen i to timer": FUOPS runs the action, and
  undoes it afterwards. On/off and open/close get the opposite action (only if
  the state really changed); an option, a mode, a number or a temperature is put
  back as it was just before.
- **Person reminders.** "Minn meg på pakken når jeg kommer hjem": sent when a
  person arrives at or leaves a zone (home by default), optionally only until a
  given time. Changes while Home Assistant was stopped are caught at startup.
- **To-do list.** All reminders in a to-do list: add an item with a due time to
  plan a reminder ("Kari: …" sends it to Kari), change the time to move it, tick
  it off or delete it to cancel it.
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

### Reminder receivers

On the FUOPS integration page, select **Add reminder receiver** (once per person
or channel). Each receiver has a name and **exactly one** way to send:

| Delivery | Example | Sent with |
|---|---|---|
| Notify entity | `notify.ntfy_info` | `notify.send_message` with title and message |
| Notify action | `notify.mobile_app_pixel` | that action with title and message, plus optional extra `data` (for example a notification channel or priority) |
| Script | `script.remind_me` | the script, with the variables `title`, `message`, `plan_id` and `due`. Do anything you like in it: ntfy tags or buttons, an announcement when someone is home, quiet hours. |

Who gets a reminder, in this order:

1. the receiver named in the request ("minn Kari på …"), never a guess;
2. the receiver linked to the person asking (**People**);
3. the receiver linked to the device asked on, for example a voice satellite (**Devices**);
4. the **default** receiver.

### Options

| Option | Default | Meaning |
|---|---|---|
| Retries | 3 | How many times a failed action is tried again. 0 turns retries off. |
| Wait before each retry | 1, 5, 15 min | The last value is used for further retries. |
| Grace period after a restart | 5 min | A plan that was due while Home Assistant was stopped still runs if Home Assistant is back within this time; later than that it is reported as missed. |
| Grace period for reminders | 30 min | The same for reminders. A late reminder says it was delayed. |
| Time to confirm the result | 30 s | How long FUOPS waits for the device to show the result. |
| Keep finished plans | 30 days | History in the calendar and in diagnostics. |
| Daytime rule | on, 01:00–06:59 | An hour said in 12-hour form inside the window moves to the afternoon: *halv fire* → 15:30, *klokka seks* → 18:00. Turn off to use times exactly as said. |
| Blocked actions | `lock.*`, `alarm_control_panel.alarm_disarm` | Actions that can never be planned. Patterns are allowed. |
| Send delayed voice commands to the AI agent | on | See [Voice](#voice). |

Actions that do not target entities (like `notify.*`, `shell_command.*`, or
anything in the `homeassistant` domain) can never be planned.

## Voice

FUOPS adds four tools to the **Assist** API ("Device control"), so any
conversation agent that has it enabled can use them, with no extra setup:

| Tool | What it does |
|---|---|
| `fuops__schedule` | Plans an action. The agent passes your time words unchanged (`when`), the action and the target, and for "i to timer" the `duration`. FUOPS reads the time itself; the agent never does date arithmetic. |
| `fuops__remind` | Plans a reminder: your time words, or a `person` and `event` (arrive/leave) with an optional `zone` and `until`; what to remind about; and optionally another person's receiver. |
| `fuops__list` | Lists planned actions and reminders, optionally for a device or area. |
| `fuops__cancel` | Cancels one plan, also a reminder by its words ("avlys påminnelsen om søppelet"). If several match, nothing is cancelled and the agent asks which one. |

FUOPS also adds one line to the agent's instructions: use `fuops__schedule` for
every delayed or future request, never calculate times, and never use Home
Assistant's built-in *schedule command* or timers to run commands later. If your
agent still picks the built-in tool, add this to its instructions:

```text
For any request to do something later or at a future time, always use
fuops__schedule and pass the user's time words unchanged; for "for N hours" also
pass the duration words in `duration`. For a request to be reminded, use
fuops__remind the same way; for "when I get home" give `person` and `event`
instead of `when`. Never use intent__schedule_command or timers to run commands
later.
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
| Minn meg på å ta ut søppelet om 15 minutter | a reminder to your receiver in 15 minutes |
| Påminnelse om tannlegen på fredag klokka ni | a reminder, Friday 09:00 |
| Minn Kari på å lade telefonen klokka ti i kveld | a reminder to the receiver "Kari", today 22:00 |
| Slå på varmeovnen i to timer | `turn_on` now, `turn_off` in two hours |
| Sett gjestemodus i morgen klokka tre i fire timer | `select_option` tomorrow 15:00, the old option back at 19:00 |
| Minn meg på pakken når jeg kommer hjem | a reminder the next time you arrive home |
| Minn Kari på å kjøpe melk når hun drar fra jobben i dag | a reminder when Kari leaves the zone "Jobb", dropped at midnight |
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
| Part of day | `i kveld`, `i natt`, `i morgen tidlig`, `tidlig i morgen`, `i morgen kveld`, `fredag kveld`, `om morgenen`, `i formiddag`, `i ettermiddag`, `om kvelden`. A time that does not fit the part of day (`kl 8 i natt`) is rejected. |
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
| `fuops.schedule` | the plan | Plan an action. Any entity the calling user may control; `target` can be entities, devices, areas, floors or labels. Optional `duration` (a phrase like "to timer", or a duration) undoes it afterwards; leave out `when` to start now. |
| `fuops.remind` | the reminder | Plan a reminder: `when`, or `person` + `event` (`arrive`/`leave`) + optional `zone` and `until`; `message`, optional `title` and `receiver` (name). |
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
active plans for the same entities. With a `duration`, `undo` lists the undo
steps (one per entity). A person reminder has `due: null`, a `due_text` like
"when Ola arrives at Home" and a `trigger`. A rejected request raises an error with a
clear message, and nothing is saved.

## Entities

| Entity | |
|---|---|
| `calendar.fuops_planned_actions` | The FUOPS calendar (when chosen in setup; the entity ID follows the name you gave it). |
| `sensor.fuops_active_plans` | Number of active plans; attribute `plans` lists the next 20. |
| `sensor.fuops_next_plan` | When the next plan runs; attribute `summary`. Person reminders have no time and are left out. |
| `todo.fuops_reminders` | All reminders. Add an item with a due date and time to plan one; "Kari: …" in front sends it to the receiver Kari, the description is the message. Change the time to move it, tick it off or delete it to cancel it. Sent and ended reminders are shown as completed. |

The event `fuops_plan` fires on every state change of a plan (`plan_id`, `kind`
(`action` or `reminder`), `state`, `action`, `entity_id`, `entity_ids`, `summary`,
`due`, `reason`, `receiver`), for the logbook and for your own automations. For a
reminder, `action` is empty and `entity_ids` is an empty list.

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

A reminder follows the same states. When it is due, FUOPS calls its receiver once;
an error is retried, and "sent" is success. A missing permission or a removed user
is never retried. Before every run FUOPS checks again that the entity still
exists (following renames, and entities removed and added back), that the action
is not blocked in the meantime, and that the data still passes the action's
schema.

Who may cancel or run a plan with an action: an administrator, the person who
made it, or someone who may control all its entities. Automations and scripts
(no user) always may.

**For a while.** A plan with a `duration` is saved as the first step plus one
undo step per entity, linked to it. Just before the first step runs, FUOPS reads
what each undo step will put back. If the entity was already like that (the
heater was already on), the undo step is cancelled, so FUOPS never turns off
something it did not turn on. The undo step is due the duration after the first
step actually succeeded. It waits while the first step is retried, and is
cancelled when the first step fails, is missed or is cancelled. An undo step
always runs, also long after a restart: putting things back is still right. Cancel
just the undo step to keep the change.

**Person reminders.** FUOPS follows the person entity. Arriving means its state
becomes the zone (`home`, or the zone's name); leaving means it was the zone and
becomes something else. `unknown` and `unavailable` are ignored. The last known
state is saved, so a change while Home Assistant was stopped is caught at
startup. A person reminder has no time: it is not in the calendar until it has
been sent, and `until` drops it (with a notification) if it was not sent by
then.

## Limitations

- Time phrases: Norwegian Bokmål only in this version.
- One-off plans only: no repeating plans and no conditions ("only if nobody is home").
- Person reminders use person entities and zones only, not other events.
- "For a while" needs an action with an opposite, or one that sets a single
  value; scripts, scenes, buttons and toggles cannot be undone. A light turned on
  with a brightness gets `turn_off`; its old brightness is not put back.
- Reminders count as done when the receiver accepted the message; FUOPS cannot
  see whether the phone showed it. No snooze or "done" buttons yet.
- To change the time of a planned action, cancel it and plan it again. Reminders
  can be moved in the to-do list.
- Voice can only plan, list and cancel plans for entities exposed to Assist.
  Reminders have no entity, so anyone who can talk to the assistant can list and
  cancel every reminder.
- Reminder texts and plan summaries are stored as said; the plan summary
  ("Turn on: Heater") is English.
- A plan made by voice on a satellite runs without a user, like the voice command
  itself would.
- Holiday names (`julaften`, `17. mai`) are not understood yet.
- Notifications are Home Assistant persistent notifications only; use the
  `fuops_plan` event for anything else.

## Troubleshooting

- **A reminder was not sent:** the notification says why. Check the receiver on
  the FUOPS integration page, and that its notify entity, action or script exists.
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
