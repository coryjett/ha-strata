# Development

```
custom_components/strata/   the integration (everything Home Assistant loads)
  strata_client.py          HTTP core: health, metrics and chat, no homeassistant imports
  config_flow.py, ...       thin Home Assistant glue
strata_client.py            test loader: imports the package copy so tests can `import strata_client`
fixtures/                   recorded /health and /metrics answers
  ha/                       recorded Home Assistant conversation API, with source URL and sha256
test_*.py                   pytest suite, all HTTP stubbed
```

## Running the tests

```bash
pip install pytest
pytest
```

The suite needs no Home Assistant install and no network. The conversation platform cannot be
imported without Home Assistant, so `test_ha_glue.py` checks its imports, overridden methods and
chat-log use against the recorded API in `fixtures/ha/`.

## Releases

The `version` in `custom_components/strata/manifest.json` matches the release tag.
