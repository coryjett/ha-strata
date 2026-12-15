<p align="center">
  <img src="docs/images/logo.png" alt="Strata logo" width="96">
</p>

<h1 align="center">Strata for Home Assistant</h1>

<p align="center">
  Monitor your <a href="https://github.com/Niko1221/Strata">Strata</a> LLM server, and talk to it through Assist, from Home Assistant.
</p>

<p align="center">
  <a href="https://hacs.xyz"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5.svg" alt="HACS Custom"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.11%2B-18BCF2.svg" alt="Home Assistant 2026.11+">
  <a href="LICENSE"><img src="https://img.shields.io/github/license/coryjett/ha-strata" alt="License"></a>
</p>

A Home Assistant integration for Strata, the local inference server. It reads Strata's own
`/health` and `/metrics` to show whether the server is up and busy, how fast it is generating,
and how much memory is left, and it adds an Assist conversation agent backed by your Strata model.
Nothing extra to install.

<p align="center">
  <img src="docs/images/dashboard-dark.png" alt="Example dashboard built from the integration's sensors (sample data)" width="100%">
</p>

## Features

- **Server status**: up, busy, state, model, engine version and drafting mode
- **Performance**: live and mean decode speed, prefill speed, queued requests and the live phase
- **Memory and cache**: free VRAM, context fill and conversation-cache use
- **Lifetime totals**: requests, tokens, prompt reuse and draft acceptance since Strata started
- **Hardware**: per-GPU load, VRAM, temperature and power, PCIe, CPU, RAM and disk
- **Assist agent**: voice and chat through Strata's OpenAI-compatible API, with Home Assistant tools, or through any other OpenAI-compatible endpoint
- **AI Task**: describe camera snapshots and other images — `ai_task.generate_data` sends the task instructions and attachments to the same model the Assist agent uses
- **Optional API key**: for a Strata started with one

## Install

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=coryjett&repository=ha-strata&category=integration)

1. In HACS, add `https://github.com/coryjett/ha-strata` as a custom repository (category **Integration**) and download it.
2. Restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration → Strata**, or use this button:

   [![Add integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=strata)

## Documentation

- [Installation](docs/installation.md)
- [Configuration](docs/configuration.md)
- [Entities](docs/entities.md)
- [Development](docs/development.md)

## License

[MIT](LICENSE)
