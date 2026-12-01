# Development

```
custom_components/strata/   the integration (everything Home Assistant loads)
  strata_client.py          HTTP core: health, metrics, chat and AI Task requests, no homeassistant imports
  config_flow.py, ...       thin Home Assistant glue
  brand/                    the icons Home Assistant shows
tests/                      the pytest suite, all HTTP stubbed
  strata_client.py          test loader: imports the package copy so tests can `import strata_client`
  test_*.py                 tests, including test_packaging.py (the HACS / Marketplace checks)
  fixtures/                 recorded /health and /metrics answers
    ha/                     recorded Home Assistant conversation and AI Task API, with source URL and sha256
examples/dashboard.yaml     the paste-in example dashboard, core cards only
conftest.py                 puts tests/ on sys.path, so `pytest` from the repo root finds the loader
hacs.json                   HACS / Home Assistant Marketplace entry: name and minimum Home Assistant
```

## Running the tests

```bash
pip install pytest
pytest
```

Run from the repo root: `conftest.py` there puts `tests/` on `sys.path`, so the
loader at `tests/strata_client.py` and the fixtures under `tests/fixtures/`
resolve. The suite needs no Home Assistant install and no network. The
conversation and AI Task platforms cannot be imported without Home
Assistant, so `tests/test_ha_glue.py` checks their imports, overridden
methods and chat-log / task use against the recorded API in
`tests/fixtures/ha/`.

## Releases

The `version` in `custom_components/strata/manifest.json` is the release tag
without its leading `v`: manifest `0.1.0` is tagged `v0.1.0`. HACS and the Home
Assistant Marketplace (built into Home Assistant since 2026.11, reading the
same `hacs/default` catalog) require the manifest version to equal the tag, so
cut the tag and bump the manifest in step. The `homeassistant` minimum must
agree between `hacs.json` and the manifest, and the manifest's `categories`
are one to three values from the Marketplace taxonomy.
`tests/test_packaging.py` checks these, and the other fields and files the
catalog reads: hacs.json, the brand icons, the translations, README.md.
