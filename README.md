# FUOPS – Planned Actions

[![Validate](https://github.com/esphm/ha-fuops/actions/workflows/validate.yml/badge.svg)](https://github.com/esphm/ha-fuops/actions/workflows/validate.yml)
[![GitHub release](https://img.shields.io/github/v/release/esphm/ha-fuops)](https://github.com/esphm/ha-fuops/releases)

Schedule any Home Assistant action for a future time, by voice:

> "Slå på varmepumpa på torsdag 24. desember klokken 16"
> "Slå på gjestemodus i morgen klokken halv fire"
> "Slå på oppvarming i bilen om 1 time"

Every plan is fully checked when you ask for it, survives restarts, and reports its
result as a persistent notification.

> **Status:** under development, not released yet.

## Features

<!-- Filled in before v0.1.0: checks at request time, restart safety, retries,
notifications, calendar, voice tools, services. -->

<!-- ha-marketplace:exclude-start -->
## Installation

Requires Home Assistant 2026.12 or newer.

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=esphm&repository=ha-fuops&category=integration)

Or add it by hand:

1. Go to **Settings** → **Marketplace** → **Add from link**.
2. Enter `esphm/ha-fuops` and select **Add**.
3. Open the repository and select **Install**.
<!-- ha-marketplace:exclude-end -->

## Setup

<!-- Calendar choice, options. -->

## Voice

<!-- Examples, the recommended agent prompt line, prefer_local_intents. -->

## Time phrases (Norwegian)

<!-- Reference table. -->

## Actions

<!-- fuops.schedule, fuops.cancel, fuops.list, fuops.parse_time, fuops.run_now -->

## Limitations

<!-- -->

## Troubleshooting

<!-- -->

## Removal

<!-- -->

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md), including how to add a time-phrase language.

## License

[MIT](LICENSE)
