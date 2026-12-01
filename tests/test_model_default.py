"""Issue #12: Assist and AI Tasks work straight after setup.

These are the suite's first tests that run against Home Assistant
itself: what they cover — which model the user step stores in the
entry's options, and which model ``chat_settings()`` resolves — is not
checkable statically, and it is exactly what a new install hits first.
They need the harness pinned in ``requirements_test.txt``
(pytest-homeassistant-custom-component, which pins homeassistant
2026.10.4): CI installs it and runs them; where the harness is not
installed — a Python older than that harness supports — the module
skips itself with importorskip, rather than taking the whole suite
down with a collection error.

The coordinator behind ``chat_settings()`` is a stub carrying only
``.data`` — the real ``summarize()`` output for a ``/health`` body —
because ``chat_settings()`` reads exactly ``data["model"]`` and
nothing else; building that value with the shipped core keeps the
shape honest without polling anything.
"""

from unittest.mock import patch

import pytest

# The gate for this one file: without the harness installed (a Python
# it does not support), the integration package cannot be imported at
# all, and one collection error would take the whole suite down. With
# the harness — CI — these tests run.
pytest.importorskip(
    "homeassistant",
    reason="needs the HA harness pinned in requirements_test.txt")

from homeassistant.exceptions import HomeAssistantError  # noqa: E402
from pytest_homeassistant_custom_component.common import (  # noqa: E402
    MockConfigEntry,
)

import strata_client  # noqa: E402
from custom_components.strata.const import (  # noqa: E402
    CONF_API_KEY,
    CONF_MODEL,
    CONF_URL,
    DOMAIN,
)
from custom_components.strata.conversation import (  # noqa: E402
    StrataConversationEntity,
    chat_settings,
)

ASSIST_NO_MODEL_ERROR = (
    "Strata: choose the model in the integration's settings "
    "before using it for Assist")


@pytest.fixture(autouse=True)
def _enable_custom_integrations(enable_custom_integrations):
    """Let the entry loader find custom_components/strata/."""
    yield


def _entry(hass, options):
    """An entry for strata.test, added to hass but never set up."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Strata",
        data={CONF_URL: "http://strata.test:8080", CONF_API_KEY: None},
        options=options,
    )
    entry.add_to_hass(hass)
    return entry


def _put_coordinator(hass, entry, model):
    """Stand in for the entry's coordinator, whose last poll read
    ``model`` from /health: only .data matters to chat_settings(), and
    it is the real summarize() output for a /health body."""
    health = {"status": "ok", "loaded": True}
    if model:
        health["model"] = model
    coordinator = strata_client.summarize(health, {})

    class _Coordinator:
        data = coordinator

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = _Coordinator()


async def test_setup_stores_health_model_as_option(hass):
    """The user step stores the model /health reports as the entry's
    model option, so Assist works before Configure is ever opened."""
    health = {"status": "ok", "loaded": True, "model": "m1"}
    with patch("custom_components.strata.config_flow.get_health",
               return_value=health), \
            patch("custom_components.strata.coordinator.get_health",
                  return_value=health), \
            patch("custom_components.strata.coordinator.get_metrics",
                  return_value={}):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "user"})
        assert result["type"] == "form"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_URL: "http://strata.test:8080"})
        assert result["type"] == "create_entry"
        entry = result["result"]
        # The model is the only option stored; the rest keep their
        # reader-side defaults.
        assert entry.options == {CONF_MODEL: "m1"}
        # Set up (the coordinator polls the patched bodies) and unload
        # again, so the coordinator's refresh timer is not left running
        # when the test ends.
        await hass.async_block_till_done()
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def test_chat_settings_falls_back_to_health_model(hass):
    """An entry with no model option — one from before this fix, or
    one added while /health named no model — gets the model the
    coordinator last read from /health."""
    entry = _entry(hass, options={})
    _put_coordinator(hass, entry, model="m1")
    assert chat_settings(hass, entry)["model"] == "m1"


async def test_explicit_model_option_wins(hass):
    """The Configure-picked option beats whatever /health reports."""
    entry = _entry(hass, options={CONF_MODEL: "m2"})
    _put_coordinator(hass, entry, model="m1")
    assert chat_settings(hass, entry)["model"] == "m2"


async def test_no_model_anywhere_still_raises(hass):
    """No option and no model ever seen: the Assist turn still fails
    with the same message, naming the fix."""
    entry = _entry(hass, options={})
    _put_coordinator(hass, entry, model=None)
    entity = StrataConversationEntity(entry)
    entity.hass = hass
    with pytest.raises(HomeAssistantError) as excinfo:
        # The model check is the first thing the turn does, before it
        # touches the user input or the chat log.
        await entity._async_handle_message(None, None)
    assert str(excinfo.value) == ASSIST_NO_MODEL_ERROR
