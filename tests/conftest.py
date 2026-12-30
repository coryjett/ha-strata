"""The fixture, the import shim and the pruning block that let one
pytest session run the integration inside Home Assistant and the
static checks next to it.

tests/test_init.py loads custom_components/strata for real, under the
test harness pinned in requirements_test.txt
(pytest-homeassistant-custom-component). The harness ships
``enable_custom_integrations`` — the fixture that makes HA's loader
look at custom_components/ instead of only at core's — in its plugins
module; re-exported here so it resolves for every test module under
tests/. The tests that need it — test_init.py's — request it by name;
deliberately not autouse, because the harness's fixture depends on
``hass`` and an autouse wiring would drag a full Home Assistant
through the static checks (test_ha_glue.py, test_model_default.py,
test_packaging.py, test_workflows.py, test_strata_client.py,
test_example_dashboard.py), which never touch it.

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

The block at the bottom keeps the harness plugin's autouse fixtures
off the static half of the suite. phcc registers autouse fixtures for
EVERY test in the session — verify_cleanup, configure_event_loop,
enable_event_loop_debug, skip_stop_scripts, reset_globals,
fail_on_log_exception, disable_http_server and the two
expected_lingering_* flags at function scope, garbage_collection and
evict_faked_translations at module scope, and configure_session_event_loop,
bcrypt_cost, mock_network, mock_get_source_ip, translations_once,
mock_zeroconf_resolver and mock_bluetooth_adapters at session scope —
and they police Home Assistant test hygiene: lingering HA tasks, timers,
socket attempts, the UTC default timezone, respx routes, script
stop-handles, HA's own globals. They assume the test ran inside that
machinery. The static checks deliberately never touch Home Assistant,
and with the plugin loaded its fixture wiring errored the whole
static half: the 2026-12-30 verifier runs measured 107, then 108 and
then 108 errors, 0 failures, one per test outside test_init.py. Three
revisions of this block failed, and what each left running is what
the fix must remove. Redefining five of the plugin's autouse names as
no-ops still errored every static test: the pinned release registers
more than five. And short-circuiting every function-scoped fixture
the plugin module defines from a tryfirst pytest_fixture_setup hook —
cutting the body, leaving the cached-result shape, registering no
teardown — still errored every static test: cutting the body is not
the whole of the per-test wiring, because the request itself pulls
in the rest (pytest-asyncio's wrapper around the plugin's async
fixtures builds a fresh asyncio.Runner around every test that
requests one, before any pytest_fixture_setup hook runs; the sync
fixtures marked through pytest_asyncio.fixture are wrapped the same
way). Pruning only the plugin module's function-scoped autouse
fixtures out of the closures still errored every static test as
well: the module- and session-scoped ones run the same plumbing
around a static module and session as the function-scoped ones run
around the test, and a static item that requests one of the plugin's
session-scoped async fixtures pulls in pytest-asyncio's session
runner the same way it pulls in the function runner. What the static
items must not do is request any of them at all, so
pytest_collection_modifyitems prunes them out of each static item's
fixture closure — the same in-place names_closure reduction pytest
itself does in prune_dependency_tree — and item.fixturenames is that
same list, so the pruned fixtures are never set up, never torn down,
and no runner is built around the test. The discriminator is the
fixture's owning module, not a list of names, and it covers every
scope: every autouse fixture the plugin package defines is covered,
including any its next release adds. A higher-scoped fixture is set
up on the first request that keeps it, and the only items that keep
the plugin's are test_init.py's, so pruning them from a static item
takes nothing away from the module that needs them. test_init.py, the
one module that runs inside Home Assistant, is the only exception and
keeps the plugin's real bodies, the hygiene fixtures and the
event-loop plumbing included. The plugin's pytest_runtest_setup
hook (it disables sockets and rewires freezegun before each test)
likewise still runs for the static tests: it patches global
plumbing, asserts nothing about the test, and the pinned release's
body cannot fail a test that opens no socket and never freezes time.
A venv without the harness defines none of this: there is no plugin
to prune, and the static tests run exactly as before.
"""

import sys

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

# Keep the harness plugin's autouse fixtures out of the static
# modules' fixture closures (see the docstring). A static item that
# does not name a fixture never sets it up, never tears it down, and
# — unlike cutting the body from a pytest_fixture_setup hook — never
# pulls in the wrapper machinery that hangs off the request itself.
# The discriminator is the owning module, not a list of names, and it
# covers every scope: every autouse fixture the plugin package
# defines is covered, including any its next release adds; a fixture
# a static test asks for by name is its own choice and stays.
# test_init.py, the one module that runs inside Home Assistant, gets
# the plugin's real bodies untouched.
if _phcc is not None:
    # The package the plugin module lives in. The discriminator is the
    # package, not the single module these fixtures happened to be
    # defined in when this was written: the plugin package has several
    # modules, and a fixture a later release moves between them is the
    # plugin's fixture all the same.
    _PHCC_PACKAGE = _phcc.__package__ or _phcc.__name__

    def _plugin_policed(name, fixtureinfo):
        """True if `name` resolves, for this item's fixtureinfo, to an
        autouse fixture defined by the harness plugin package. The
        last entry of name2fixturedefs is the one that wins for the
        item; if a conftest nearer the test shadows the name, that
        definition is not the plugin's and stays. Every scope counts:
        a module- or session-scoped plugin fixture runs the same Home
        Assistant plumbing around a static module and session as the
        function-scoped ones run around the test, and it is set up on
        the first request that keeps it — the only items that keep
        the plugin's are test_init.py's. Only the autouse ones: the
        plugin's plain fixtures — hass, aiohttp_client, hass_storage
        and the rest — reach a closure only because some test asked
        for them, and the hook leaves every asked name alone."""
        fixturedefs = fixtureinfo.name2fixturedefs.get(name)
        if not fixturedefs:
            return False
        fixturedef = fixturedefs[-1]
        module = getattr(fixturedef.func, "__module__", "")
        return (module == _phcc.__name__
                or module.startswith(_PHCC_PACKAGE + ".")) and bool(
            getattr(fixturedef, "_autouse", False))

    def pytest_collection_modifyitems(items):
        for item in items:
            if getattr(item, "path", None) is None:
                continue
            if item.path.name == "test_init.py":
                continue
            fixtureinfo = getattr(item, "_fixtureinfo", None)
            if fixtureinfo is None:
                continue
            # A name the test asks for itself — in its signature or
            # through an indirect parametrize — is the test's own
            # choice, and autouse-ness alone cannot tell it apart from
            # a fixture the plugin forced into the closure: pruning a
            # requested one leaves the argument in the function's
            # signature and pytest dies with a KeyError filling it.
            callspec = getattr(item, "callspec", None)
            asked = set(fixtureinfo.argnames)
            asked.update(getattr(callspec, "params", None) or ())
            policed = {name for name in fixtureinfo.names_closure
                       if name not in asked
                       and _plugin_policed(name, fixtureinfo)}
            if policed:
                # names_closure is the very list item.fixturenames
                # aliases, and slice-assigning it is how pytest's own
                # prune_dependency_tree reduces a closure: the pruned
                # names are never requested, so their bodies, their
                # teardowns and the event-loop runner pytest-asyncio
                # wraps around async-fixture requests never run.
                fixtureinfo.names_closure[:] = [
                    name for name in fixtureinfo.names_closure
                    if name not in policed
                ]
