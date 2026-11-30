# Installation

## Requirements

- Home Assistant 2026.11 or newer (the Assist agent uses that release's conversation API; older
  versions refuse to load the integration).
- A running [Strata](https://github.com/Niko1221/Strata) server reachable from Home Assistant.

There are no Python requirements to install: the integration uses only what ships with Home Assistant.

## HACS (recommended)

1. Open **HACS → ⋮ → Custom repositories**.
2. Add `https://github.com/coryjett/ha-strata` with category **Integration**.
3. Find **Strata** in HACS and select **Download**.
4. Restart Home Assistant.
5. Go to **Settings → Devices & services → Add integration → Strata** and follow [Configuration](configuration.md).

## Manual

1. Download the latest release, or clone this repository.
2. Copy `custom_components/strata/` into `<config>/custom_components/strata/`.
3. Restart Home Assistant and add the integration as above.

## Upgrading

Update through HACS, or replace the `custom_components/strata/` folder, then restart Home Assistant.
Your settings are kept.
