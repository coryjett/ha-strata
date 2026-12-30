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

The block at the bottom shadows the harness's per-test autouse
fixtures. phcc registers verify_cleanup, configure_event_loop,
enable_event_loop_debug, skip_stop_scripts and reset_globals as
autouse for EVERY test in the session, and they police Home
Assistant test hygiene: lingering HA tasks, timers, threads and
socket attempts, the UTC default timezone, respx routes, script
stop-handles, HA's own globals. They assume the test ran inside
that machinery. The static half of this suite deliberately never
touches Home Assistant, and under a harness venv those fixtures
run against tests that have nothing to police — verify_cleanup
reaches for an event loop and Home Assistant state, and its
assertions are about HA machinery a static test never runs — and
the whole half errored (the 2026-12-30 verifier run: 107 errors,
0 failures, one per test outside test_init.py). So the
names are redefined here, one scope closer than the plugin: every
test module under tests/ gets the no-op, and test_init.py — the
only module that runs inside Home Assistant — gets the plugin's
real fixture bodies handed back untouched, called with the same
fixture arguments pytest would pass them. A venv without the
harness defines none of this: the plugin registered nothing to
shadow, and the static tests run exactly as before.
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

# Shadow the harness's per-test autouse fixtures (see the docstring):
# a no-op for the static modules, the plugin's real body for
# test_init.py. The plugin's attribute is a FixtureFunctionDefinition,
# not the function itself — calling it raises by design — so the
# undecorated function is reached the way pytest itself reaches it:
# _get_wrapped_function() (9.0.3, the release the harness pins, and
# 9.2.0 both have it; .func is the name newer releases give it).
# Invoking that body with the same fixture arguments the plugin's
# version requested reproduces the original setup/teardown exactly,
# for the one module that runs inside Home Assistant.
if _phcc is not None:

    def _fixture_body(fixturedef):
        body = getattr(fixturedef, "func", None)
        if body is not None:
            return body
        get_wrapped = getattr(fixturedef, "_get_wrapped_function", None)
        if get_wrapped is not None:
            return get_wrapped()
        return fixturedef._fixture_function

    def _runs_inside_home_assistant(request):
        return request.node.path.name == "test_init.py"

    @pytest.fixture(autouse=True)
    def verify_cleanup(request):
        if _runs_inside_home_assistant(request):
            yield from _fixture_body(_phcc.verify_cleanup)(
                request.getfixturevalue("expected_lingering_tasks"),
                request.getfixturevalue("expected_lingering_timers"),
            )
            return
        yield

    @pytest.fixture(autouse=True)
    def skip_stop_scripts(request):
        if _runs_inside_home_assistant(request):
            yield from _fixture_body(_phcc.skip_stop_scripts)(
                request.getfixturevalue("wait_for_stop_scripts_after_shutdown"),
            )
            return
        yield

    @pytest.fixture(autouse=True)
    def reset_globals(request):
        if _runs_inside_home_assistant(request):
            _fixture_body(_phcc.reset_globals)()

    @pytest.fixture(autouse=True)
    async def configure_event_loop(request):
        if _runs_inside_home_assistant(request):
            await _fixture_body(_phcc.configure_event_loop)()

    @pytest.fixture(autouse=True)
    async def enable_event_loop_debug(request):
        if _runs_inside_home_assistant(request):
            await _fixture_body(_phcc.enable_event_loop_debug)()
