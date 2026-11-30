# Strata for Home Assistant (#903)

A Home Assistant custom integration for [Strata](../../box/strata/) — the
LLM server — written for any Strata install, not just this lab's. It
adds two things:

- **Sensors for the server**: is it up, is it busy, what model and
  engine version, tokens/s, queue depth, VRAM headroom, conversation
  cache state. Polled from Strata's own `/health` and `/metrics`.
- **An Assist conversation agent**: HA's voice/Assist pipeline talks to
  Strata's OpenAI-compatible `/v1` directly (tools included), or to
  any OpenAI-compatible endpoint you point it at — for example a
  gateway in front of the same server with per-client keys and
  metrics.

No third-party Python packages to install: `requirements: []`. The core
is stdlib `urllib`; the conversation platform additionally imports
`probatio`, which Home Assistant itself depends on (its `llm` helper
uses it), so an install pulls nothing extra.

The Assist agent is written against **Home Assistant 2026.11**'s
conversation API — `manifest.json` declares `homeassistant: 2026.11.0`
and an older HA refuses the integration instead of failing to load the
platform.

## Install

Copy `custom_components/strata/` (this directory's package) into
`<config>/custom_components/strata/` on your HA host and restart HA —
or add this repository through HA's Marketplace "Add from link".
Installing copies only the package; everything the integration runs,
including its HTTP core, lives inside it.

## Setup

Settings → Devices & Services → Add Integration → **Strata**.

- **Strata URL** — the server root, default `http://localhost:8080`.
  Validated with `GET /health` before the entry is created.
- **API key** — only if your Strata was started with one. The key rides
  on every request this integration makes, `/health` and `/metrics`
  included: a Strata started with a key answers 401 to a keyless
  `/health`, so without it a correct key could never get past this
  validation. A 401/403 is reported as an auth error rather than
  silently retried.

Then open the integration's **Configure** (options) to choose the
Assist behaviour:

| Setting | Default | Meaning |
| --- | --- | --- |
| Polling interval | 15 s | how often `/health` + `/metrics` are read |
| Assist endpoint | `strata` | where the conversation agent sends chat: this server's own `/v1`, or `custom` |
| Custom endpoint | — | base URL (+ optional key) of any OpenAI-compatible endpoint, e.g. `https://gateway.example.net/v1`; validated with `/v1/models` |
| Model | first listed | offered from the chosen endpoint's `/v1/models` |
| Extra system prompt | empty | prepended as a `system` message |
| Home Assistant tools | `assist` | whether the model may call HA's LLM API tools (max 10 tool rounds per turn) |
| Max tokens / temperature | 512 / 0.7 | generation parameters |

The integration never replaces HA's default agent: choose its
`conversation.strata…` entity as the agent of a voice assistant
(Settings → Voice assistants) to use it. Tool calls go through HA's LLM
API — `assist` is what gives the model devices to control (the entity
declares `CONTROL` only when that is set), `none` makes it a plain chat
model with no tools.

The API key travels only in an `Authorization` header — never in a
URL, an exception message or a log line.

## Entities

Binary sensors: `up` (`/health` says ok and loaded) and `busy` (the
engine's live state is not `idle`).

Sensors: `model`, `engine_version`, `state`, `drafting`, `queued`
(requests), `tok_s`, `tok_s_mean`, `prefill_tok_s_mean` (tok/s),
`prompt_tokens`, `generated`, `max_context` (tokens), `vram_free_mib`
(MiB), `cache_parked`, `cache_slots`, `cache_restores` (conversation
cache).

A failed poll makes every entity **unavailable**, never zero — a
server that did not answer must not read as a server at rest. A field
some Strata version does not report reads as unknown, not zero.

## Repo layout (why the core is inside the package)

Installing a custom integration copies only
`custom_components/strata/`, so the integration's HTTP core lives at
`custom_components/strata/strata_client.py` — the one copy that ships.
The glue (`config_flow`, `coordinator`, `sensor`, `binary_sensor`,
`conversation`) is thin and imports it relatively.

The core has no `homeassistant` imports and is what this repo's CI
tests: `strata_client.py` at the tool root loads that same file by
path, and `test_strata_client.py` / `test_ha_glue.py` exercise it
(plus the manifest, strings and translations) with plain pytest and
every HTTP call stubbed. `fixtures/live/metrics.json` is the verbatim
`GET /metrics` capture the test fixtures were trimmed from.

The conversation platform cannot be imported here (no Home Assistant),
and its failure modes are invisible until HA loads it: an import of a
name the package does not export is one line in the startup log, and a
method Home Assistant never calls leaves an agent that loads and stays
silent. So `fixtures/ha/` records the API it is written for — the
conversation package's `__all__`, `ConversationEntity`, `ChatLog` and
`helpers.llm` — captured from upstream at the pinned release, each file
naming its source URL and sha256. `test_ha_glue.py` checks the
platform's imports, its overridden methods, its chat-log usage and its
`llm` names against those records, and that the key reaches
`get_health` / `get_metrics` at every call site.

CI runs this tool as its own `test:tools:matrix` entry (`ha-strata`),
like every other tool directory.
