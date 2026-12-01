"""The fixture that lets tests/ run the integration inside Home
Assistant.

tests/test_init.py loads custom_components/strata for real, under the
test harness pinned in requirements_test.txt
(pytest-homeassistant-custom-component). The harness ships
``enable_custom_integrations`` — the fixture that makes HA's loader
look at custom_components/ instead of only at core's — in its plugins
module; re-exported here so it resolves for every test module under
tests/. The tests that need it — test_init.py's — request it by name;
deliberately not autouse, because the harness's fixture depends on
``hass`` and an autouse wiring would drag a full Home Assistant
through the static checks (test_ha_glue.py, test_packaging.py,
test_workflows.py, test_strata_client.py, test_example_dashboard.py),
which never touch it.

The import is guarded for the reason test_workflows.py gives for
banning a module-level ``import yaml``: a module-level import of a
CI-only dependency stops the harness-free half of the suite at
collection in a venv without it. Without the harness the name stays
unbound — and the only tests that request it live in test_init.py,
whose own importorskip guards skip that module wholesale without the
harness, so the unbound name is never requested.
"""

try:
    from pytest_homeassistant_custom_component.plugins import (  # noqa: F401
        enable_custom_integrations,
    )
except ImportError:
    pass
