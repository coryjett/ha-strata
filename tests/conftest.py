"""The fixture and the import shim that let tests/ run the integration
inside Home Assistant.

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
whose skipif mark skips them at run time without the harness, so the
unbound name is never requested.

The block after it is the voluptuous alias, for the same guarded
reason. config_flow.py builds its schemas with vol.*, but Home
Assistant 2026.9 moved schema validation to probatio — a clean-room
reimplementation of the same API — and stopped installing
voluptuous, so a harness venv (HA 2026.10.4, pinned in
requirements_test.txt) can have no voluptuous module at all:
test_init.py's import of the config flow then dies with
ModuleNotFoundError, and test_init.py's import gate reads a missing
module as a venv that cannot host the integration and skips its
four tests — silently, which is worse than a failure: the harness
tests would not run in the one venv that can run them. The real fix
is porting config_flow.py to probatio — outside this brief's file
list — so the test harness hands the name over first: wherever
probatio is present and voluptuous is not, alias it before any test
module imports the package. The names config_flow uses — Schema,
Required, Optional, All, Coerce, Range, In — are all in probatio's
voluptuous-compatibility surface; ai_task.py and conversation.py
already import probatio itself for to_openapi. A venv that already
provides voluptuous — real, or Home Assistant's own compat alias
where the release installs one — keeps it: the try below is a no-op
there. A bare venv has neither, and test_init.py's skipif skips the
tests that would need the alias.

The block at the bottom refuses to set up the harness plugin's
fixtures for the static half of the suite. phcc registers autouse
fixtures for EVERY test in the session — verify_cleanup,
configure_event_loop, enable_event_loop_debug, skip_stop_scripts,
reset_globals and the rest — and they police Home Assistant test
hygiene: lingering HA tasks, timers, threads and socket attempts,
the UTC default timezone, respx routes, script stop-handles, HA's
own globals. They assume the test ran inside that machinery. The
static checks deliberately never touch Home Assistant, and with the
plugin loaded its per-test fixture setup errored the whole static
half: the 2026-12-30 verifier runs measured 107 and then 108 errors,
0 failures, one per test outside test_init.py — the second of those
with five of the plugin's autouse fixture names already redefined
as no-ops one scope closer than the plugin, which is what an earlier
revision of this block did. What still errored then shows the fix
cannot be a hand-picked list of names, so the discriminator is the
fixture's owning module: pytest_fixture_setup is a firstresult hook,
conftests are registered after plugins, and for every
function-scoped fixture the plugin module defines the hook leaves
behind the cached-result shape and returns, short-circuiting the
real body — everywhere but test_init.py, the one module that runs
inside Home Assistant. The plugin's session- and module-scoped
fixtures are left alone: they are global plumbing (bcrypt rounds,
network and translation mocks, gc stops), they assert nothing about
a test, and the first static item would otherwise cache their skip
for the whole session and take that plumbing from test_init.py too.
The plugin's pytest_runtest_setup hook (it disables sockets and
rewires freezegun before each test) likewise still runs for the
static tests: it patches global plumbing, asserts nothing about the
test, and the pinned release's body cannot fail a test that opens no
socket and never freezes time. A venv without the harness defines
none of this: there is no plugin to skip, and the static tests run
exactly as before.
"""

import sys

import pytest

try:
    from pytest_homeassistant_custom_component import plugins as _phcc
    from pytest_homeassistant_custom_component.plugins import (  # noqa: F401
        enable_custom_integrations,
    )
except ImportError:
    _phcc = None

# Alias probatio under the voluptuous name when nothing else
# provides it (see the docstring): a conftest runs before any test
# module is imported, so config_flow's ``import voluptuous as vol``
# finds the module here first.
try:
    import voluptuous  # noqa: F401
except ImportError:
    try:
        import probatio

        sys.modules["voluptuous"] = probatio
    except ImportError:
        pass

# Refuse to set up the harness plugin's fixtures for the static
# modules (see the docstring). pytest_fixture_setup is a firstresult
# hook and conftests are registered after plugins, so this runs
# before the plugin's own setup: leaving behind the cached-result
# shape and returning a value short-circuits the real setup, so the
# fixture body never runs and its teardown is never registered. The
# discriminator is the owning module, not a list of names — every
# function-scoped fixture the plugin defines is covered, including
# any its next release adds. test_init.py, the one module that runs
# inside Home Assistant, gets the real bodies untouched.
if _phcc is not None:
    _NOT_SET_UP = object()

    @pytest.hookimpl(tryfirst=True)
    def pytest_fixture_setup(fixturedef, request):
        if getattr(fixturedef.func, "__module__", None) != _phcc.__name__:
            return None
        # Only the function-scoped ones police a single test. The
        # session- and module-scoped plugin fixtures are global
        # plumbing — bcrypt rounds, network and translation mocks,
        # gc stops — they assert nothing about a test, and the first
        # static item would otherwise cache their skip for the whole
        # session, taking that plumbing from test_init.py too.
        if fixturedef.scope != "function":
            return None
        if request.node.path.name == "test_init.py":
            return None
        # The shape FixtureDef.execute leaves behind: (value, cache
        # index, no-exception). getfixturevalue reads it back and
        # hands out the value; no finalizer was added, so there is
        # no teardown to skip.
        fixturedef.cached_result = (_NOT_SET_UP, 0, None)
        return _NOT_SET_UP
