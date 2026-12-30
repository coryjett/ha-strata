"""The integration inside a real Home Assistant.

Two loader-level bugs reached the live HA on 2026-11-30 — an
options-flow hook declared ``async``, and a ``BinarySensorDeviceClass``
the enum does not have — and neither is visible to the static checks:
both explode only when Home Assistant itself imports and sets up the
package. So this module does exactly that. The harness (pinned in
requirements_test.txt, wired in conftest.py) builds one Home Assistant
per test and lets the loader find custom_components/strata; every HTTP
call is answered by ``FakeSession`` below, so no test can reach the
network. The canned answers are the recorded fixtures: health.json,
the verbatim /metrics capture under fixtures/live/, and a /v1/models
body naming the recorded model id.

The harness plugin registers autouse fixtures for every test in the
session; tests/conftest.py prunes every function-scoped fixture that
module defines out of the other modules' fixture closures,
everywhere except this file, to keep that wiring off the static half
of the suite — so these four tests still run with the harness's real
fixtures, ``hass`` and the autouse hygiene checks included. See the
conftest docstring.

CI installs the harness (tests.yml installs requirements_test.txt,
which needs Python 3.14), so the tests run in full there. That venv
has no voluptuous — Home Assistant 2026.9 moved schema validation
to its probatio reimplementation and stopped installing it — while
config_flow.py still builds its schemas with vol.*; the conftest
aliases probatio under the voluptuous name so the import block
below gets a package it can actually load. Without the alias the
config flow's import would raise ModuleNotFoundError: voluptuous,
the gate below would read that as a venv that cannot host the
integration, and these tests would skip in CI too — silently, the
one outcome this file must never allow for the venv that installs
requirements_test.txt.

An interpreter that never installed requirements_test.txt — the
bare venvs that run the static half of the suite — gets the mark
below instead: it skips the four tests at RUN time, and the
harness-dependent imports sit behind the same flag so collection
never raises on them either. Deliberately not a collection-time
importorskip: that leaves pytest with nothing collected (exit code
5), which a per-file pass over this file reads as a failing test;
a run-time skip reports the tests skipped and exits 0.

The same run-time skip covers a harness venv that is not CI's: a
prebuilt one, never built from requirements_test.txt, can run a
Home Assistant older than the integration's own minimum (hacs.json:
2026.11.0), and such a venv cannot import the package at all —
ai_task.py and conversation.py import probatio at module level,
and Home Assistant only started installing probatio in 2026.9. So
the import block below runs under a try for ModuleNotFoundError
alone: a whole module the venv does not have is a fact about the
venv, and the four tests skip with the exception as the reason. A
missing NAME is deliberately not caught: ImportError "cannot import
name ..." and AttributeError are the integration meeting a Home
Assistant surface it was not written for — the exact loader bugs
this file exists to catch — and those still error the file at
collection, here and in CI, where they belong.

What each test pins:

* test_config_flow_creates_entry — the user step validates with
  /health and ends in create_entry.
* test_entry_sets_up_and_loads_platforms — an entry reaches LOADED,
  and every platform in PLATFORMS imports and registers entities.
* test_options_flow_opens — options.async_init returns the init form
  (an async async_get_options_flow dies right here), and saving walks
  init -> model -> assist.
* test_conversation_agent_registered — the Assist agent entity exists
  once a model is set.

Every test that sets an entry up also unloads it before finishing:
async_unload_entry is part of what the lifecycle has to get right,
and closing the lifecycle inside the test keeps the harness's ``hass``
teardown from unloading our entries on its own — a failure there
surfaces as a fixture error, far from the code that caused it.
"""

import importlib.util
import json
import pathlib

import pytest

# The CI-only harness (see the docstring): present wherever
# requirements_test.txt was installed, absent in a bare venv.
# Everything imported below — homeassistant,
# the harness's MockConfigEntry, and custom_components.strata itself —
# needs it, so the imports sit behind this flag and the tests behind
# the mark built from it; collection succeeds either way, and without
# the harness the four tests skip at run time (exit code 0).
HARNESS = (importlib.util.find_spec("pytest_homeassistant_custom_component")
           is not None
           and importlib.util.find_spec("homeassistant") is not None)
_SKIP = "the HA test harness (requirements_test.txt) is not installed"

if HARNESS:
    try:
        from homeassistant.config_entries import ConfigEntryState
        from homeassistant.data_entry_flow import FlowResultType
        from homeassistant.helpers import entity_registry as er
        from pytest_homeassistant_custom_component.common import (
            MockConfigEntry,
        )

        from custom_components.strata import (
            PLATFORMS,
            ai_task,
            config_flow,
            conversation,
            coordinator,
        )
        from custom_components.strata.const import (
            CONF_API_KEY,
            CONF_ASSIST_ENDPOINT,
            CONF_LLM_API,
            CONF_MAX_TOKENS,
            CONF_MODEL,
            CONF_POLL_INTERVAL,
            CONF_PROMPT,
            CONF_TEMPERATURE,
            CONF_URL,
            DOMAIN,
            ENDPOINT_STRATA,
            LLM_API_ASSIST,
        )
    except ModuleNotFoundError as exc:
        # Only a whole missing module (see the docstring): a harness
        # venv whose Home Assistant predates the integration's own
        # minimum can lack a module the package imports — probatio,
        # which Home Assistant only started installing in 2026.9,
        # is what ai_task.py and conversation.py need. That is a
        # fact about the venv, so the tests skip with the exception
        # as the reason. A missing NAME — ImportError "cannot import
        # name ..." or AttributeError, the shape of a
        # BinarySensorDeviceClass the enum does not have — is the
        # loader bug these tests exist to catch and is deliberately
        # NOT caught: it still errors the file at collection.
        HARNESS = False
        _SKIP = f"this venv cannot import the integration: {exc}"

pytestmark = pytest.mark.skipif(not HARNESS, reason=_SKIP)

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _fixture(*parts):
    with open(FIXTURES.joinpath(*parts), encoding="utf-8") as fh:
        return json.load(fh)


# GET /health — the recorded answer the config flow validates against.
HEALTH = _fixture("health.json")
# GET /metrics — the body inside the capture envelope at
# fixtures/live/metrics.json.
METRICS = _fixture("live", "metrics.json")["response"]
# GET /v1/models — one model, the id health.json records, so the entry
# title (health's model) and the options model are the same string.
MODELS = [HEALTH["model"]]

SERVER_URL = "http://strata.test:8080"


class FakeResponse:
    """A finished answer: status plus a body already parsed."""

    def __init__(self, body):
        self.status = 200
        self._body = body

    def json(self):
        return self._body


class FakeSession:
    """Stands in for UrllibSession in every module of the package.

    Answers the three GETs these tests make and fails loudly on
    anything else — no network, ever. Constructor arguments are
    accepted and ignored: the coordinator and the flows build a bare
    UrllibSession(), the conversation and AI Task entities pass a
    timeout.
    """

    def __init__(self, *args, **kwargs):
        pass

    def get(self, url, headers=None):
        if url.endswith("/health"):
            return FakeResponse(HEALTH)
        if url.endswith("/metrics"):
            return FakeResponse(METRICS)
        if url.endswith("/models"):
            return FakeResponse({"data": [{"id": m} for m in MODELS]})
        raise AssertionError(f"unexpected GET {url}")

    def post_json(self, url, payload, headers=None, stream=False):
        raise AssertionError(f"unexpected POST {url}")


@pytest.fixture
def mock_http(monkeypatch):
    """Replace UrllibSession wherever the package imports it, so every
    HTTP call — flow validation, coordinator poll, chat — lands on
    FakeSession."""
    for module in (config_flow, coordinator, conversation, ai_task):
        monkeypatch.setattr(module, "UrllibSession", FakeSession)


def add_entry(hass, options=None):
    """A configured (not yet set-up) entry for the fake Strata."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Strata",
        data={CONF_URL: SERVER_URL, CONF_API_KEY: None},
        options=options or {},
    )
    entry.add_to_hass(hass)
    return entry


async def test_config_flow_creates_entry(hass, enable_custom_integrations,
                                         mock_http):  # verifier: guard-test
    """The user step: URL + optional key, validated with /health.

    There is no menu or metrics step in this flow — the user step is
    the whole config flow — so the canned /health answer is all it
    takes to reach create_entry.
    """
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"})
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_URL: SERVER_URL, CONF_API_KEY: ""},
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    # The title is the model health.json reports; the empty key field
    # becomes None, never "".
    assert result["title"] == HEALTH["model"]
    assert result["data"] == {CONF_URL: SERVER_URL, CONF_API_KEY: None}

    # Creating an entry from the flow sets it up, and with the HTTP
    # mocked the coordinator's first poll succeeds.
    await hass.async_block_till_done()
    assert result["result"].state is ConfigEntryState.LOADED

    entry = result["result"]
    await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_entry_sets_up_and_loads_platforms(hass,
                                                 enable_custom_integrations,
                                                 mock_http):  # verifier: guard-test
    """An entry reaches LOADED, every platform registers entities,
    and the entry unloads cleanly.

    Platform names double as the entity_id domains, so one entity per
    domain in the entity registry is the proof that all four of
    PLATFORMS imported (an ImportError in a platform leaves its
    entities missing and the entry in setup_error) and registered.
    """
    entry = add_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    # The coordinator ran its first poll against the canned answers.
    assert hass.data[DOMAIN][entry.entry_id].data["model"] == HEALTH["model"]

    registry = er.async_get(hass)
    registered = registry.async_entries_for_config_entry(entry.entry_id)
    platforms = {e.entity_id.split(".", 1)[0] for e in registered}
    assert platforms == set(PLATFORMS), (
        f"expected entities from every platform in PLATFORMS "
        f"{sorted(PLATFORMS)}, got {sorted(platforms)}")

    # Named entities of each platform, by unique_id — and the up
    # binary sensor really reads the canned /health (status ok,
    # loaded true).
    up = registry.async_get_entity_id("binary_sensor", DOMAIN,
                                      f"{entry.entry_id}-up")
    assert up is not None
    assert hass.states.get(up).state == "on"
    assert registry.async_get_entity_id("binary_sensor", DOMAIN,
                                        f"{entry.entry_id}-busy") is not None
    assert registry.async_get_entity_id("sensor", DOMAIN,
                                        f"{entry.entry_id}-model") is not None
    assert registry.async_get_entity_id("ai_task", DOMAIN,
                                        f"{entry.entry_id}-ai-task") is not None

    # The unload path too: platforms go first, the coordinator is
    # popped from hass.data, and the entry comes back NOT_LOADED.
    await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert entry.entry_id not in hass.data[DOMAIN]


async def test_options_flow_opens(hass, enable_custom_integrations,
                                  mock_http):  # verifier: guard-test
    """options.async_init returns the init form.

    This is the check the 2026-11-30 incident needs: with
    async_get_options_flow declared ``async``, the flow manager never
    gets an OptionsFlow object and this dies. Then the flow is walked
    to the end — init -> model -> assist — against the canned
    /v1/models, and saving reloads the entry.
    """
    entry = add_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_POLL_INTERVAL: 30, CONF_ASSIST_ENDPOINT: ENDPOINT_STRATA},
    )
    # The strata endpoint needs no custom step: the model step comes
    # next, its choices from the canned /v1/models.
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "model"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_MODEL: MODELS[0]})
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "assist"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_PROMPT: "Answer briefly.",
         CONF_LLM_API: LLM_API_ASSIST,
         CONF_MAX_TOKENS: 256,
         CONF_TEMPERATURE: 0.5},
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_MODEL] == MODELS[0]
    assert entry.options[CONF_POLL_INTERVAL] == 30

    # The update listener reloads the entry on an options change; with
    # the HTTP still mocked the reload lands back on LOADED.
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_conversation_agent_registered(hass, enable_custom_integrations,
                                             mock_http):  # verifier: guard-test
    """Once a model is set, the Assist agent entity exists.

    The conversation platform registers one entity per entry (its
    unique_id is the entry id); without it Assist just never offers
    Strata, which is exactly the silent failure a platform that fails
    to import produces.
    """
    entry = add_entry(hass, options={CONF_MODEL: MODELS[0]})
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    agent = er.async_get(hass).async_get_entity_id(
        "conversation", DOMAIN, entry.entry_id)
    assert agent is not None, "no conversation entity for the entry"
    assert hass.states.get(agent) is not None

    await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
