"""Issue #12: Assist and AI Tasks work straight after setup.

What these tests pin — the model the user step stores in the entry's
options, and the model ``chat_settings()`` resolves for a turn — is the
first thing a fresh install hits, and it is behaviour, not text, so
they run the shipped code. Like the rest of the suite, nothing here
imports homeassistant: ``async_step_user``, ``chat_settings`` and
``_async_handle_message`` are extracted from config_flow.py and
conversation.py by AST and executed with stubbed Home Assistant
plumbing — the pattern test_ha_glue.py's gpu-plan checks establish —
and the constants come from const.py itself. The stubs cover exactly
what the extracted code touches: entry data/options dicts, a
``hass.data`` dict, the flow's executor-job and create/show-form
calls, and the exception classes the raise sites name.

The ``chat_settings()`` harness calls the function with the arity the
file defines (issue #12 added the ``hass`` parameter), so these tests
pin the model resolution, not the signature — which is also what lets
the two guard-marked tests below hold on both sides of the fix.

The coordinator behind the fallback is a stub carrying only ``.data``
— the real ``summarize()`` output for a ``/health`` body — because
``chat_settings()`` reads exactly ``data["model"]`` and nothing else;
building that value with the shipped core keeps the shape honest
without polling anything.
"""

import ast
import asyncio
import inspect
import pathlib

import pytest

import strata_client

ROOT = pathlib.Path(__file__).parents[1]
PACKAGE = ROOT / "custom_components" / "strata"

ASSIST_NO_MODEL_ERROR = (
    "Strata: choose the model in the integration's settings "
    "before using it for Assist")


class HomeAssistantError(Exception):
    """Stub of homeassistant.exceptions.HomeAssistantError: the raise
    site and its message are what the last test checks, and the suite
    never imports HA."""


def const_values():
    """const.py's constants, read from the file: the extracted code
    looks these names up in its exec namespace, and the assertions use
    the same values the integration ships with."""
    tree = ast.parse((PACKAGE / "const.py").read_text(encoding="utf-8"))
    values = {}
    for node in tree.body:
        if not (isinstance(node, ast.Assign)
                and isinstance(node.targets[0], ast.Name)):
            continue
        name = node.targets[0].id
        value = node.value
        if isinstance(value, ast.Constant):
            values[name] = value.value
        elif isinstance(value, ast.List) and all(
                isinstance(element, ast.Name) for element in value.elts):
            values[name] = [values[element.id] for element in value.elts]
    return values


CONST = const_values()
CONF_API_KEY = CONST["CONF_API_KEY"]
CONF_MODEL = CONST["CONF_MODEL"]
CONF_URL = CONST["CONF_URL"]
DOMAIN = CONST["DOMAIN"]


def extract(module, kind, name):
    """The source of one def of `kind` named `name` in a package
    module, exactly as shipped."""
    source = (PACKAGE / module).read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, kind) and node.name == name:
            return ast.get_source_segment(source, node)
    raise AssertionError(f"{module} has no {kind.__name__} {name}")


def run_chat_settings():
    """conversation.py's chat_settings, executed with its const names
    in place and placeholders for the two HA classes that appear only
    in its annotations."""
    source = extract("conversation.py", ast.FunctionDef, "chat_settings")
    namespace = dict(CONST, HomeAssistant=object, ConfigEntry=object)
    exec(compile(source, "<conversation.py chat_settings>", "exec"),
         namespace)
    return namespace["chat_settings"]


def resolve_settings(hass, entry=None):
    """The shipped chat_settings(), adapted to the arity it defines:
    issue #12 added the hass parameter, and these tests are about
    which model comes back, not how many arguments it takes. It also
    stands in for chat_settings in the exec'd _async_handle_message's
    namespace, where the shipped call site — one argument before the
    fix, two after — decides how it is called."""
    chat_settings = run_chat_settings()
    if entry is None:
        # The exec'd handle_message called this as chat_settings(entry).
        return chat_settings(hass)
    if len(inspect.signature(chat_settings).parameters) >= 2:
        return chat_settings(hass, entry)
    return chat_settings(entry)


class _Entry:
    """An entry for strata.test, never set up: only .data, .options
    and .entry_id are ever read."""

    def __init__(self, options):
        self.data = {CONF_URL: "http://strata.test:8080",
                     CONF_API_KEY: None}
        self.options = options
        self.entry_id = "entry-test"


class _Hass:
    def __init__(self):
        self.data = {}


def _put_coordinator(hass, entry, model):
    """Stand in for the entry's coordinator, whose last poll read
    ``model`` from /health: only .data matters to chat_settings(), and
    it is the real summarize() output for a /health body."""
    health = {"status": "ok", "loaded": True}
    if model:
        health["model"] = model
    coordinator_data = strata_client.summarize(health, {})

    class _Coordinator:
        data = coordinator_data

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = _Coordinator()


def run_user_step(user_input, health):
    """config_flow.py's async_step_user, executed with stubbed flow
    plumbing: the executor job runs inline and async_create_entry /
    async_show_form return what they were handed. get_health is the
    one seam — it answers with the /health body the test names — so
    the step itself runs exactly as shipped."""
    source = extract("config_flow.py", ast.AsyncFunctionDef,
                     "async_step_user")

    class _Schema:
        def __init__(self, schema):
            self.schema = schema

    class _Vol:
        Schema = _Schema

        @staticmethod
        def Required(name, default=None):
            return name

        @staticmethod
        def Optional(name, default=None):
            return name

    class _FlowHass:
        async def async_add_executor_job(self, func, *args):
            return func(*args)

    class _Flow:
        hass = _FlowHass()

        def async_create_entry(self, *, title, data, options=None):
            return {"type": "create_entry", "title": title, "data": data,
                    "options": options}

        def async_show_form(self, **kwargs):
            return {"type": "form", **kwargs}

    namespace = dict(
        CONST,
        vol=_Vol,
        get_health=lambda url, session, api_key: health,
        UrllibSession=lambda: None,
        AuthError=type("AuthError", (Exception,), {}),
        ConnectError=type("ConnectError", (Exception,), {}),
    )
    exec(compile(source, "<config_flow.py async_step_user>", "exec"),
         namespace)
    return asyncio.run(
        namespace["async_step_user"](_Flow(), user_input))


def assist_turn(hass, entry):
    """One Assist turn through conversation.py's _async_handle_message
    as shipped, with the real chat_settings() from the same file in
    its namespace and stubs for every Home Assistant name it mentions.
    The model check is the first thing the turn does, so a turn with
    no model anywhere raises before any stub is touched — which is why
    user_input and chat_log can be None."""
    source = extract("conversation.py", ast.AsyncFunctionDef,
                     "_async_handle_message")
    namespace = dict(
        CONST,
        chat_settings=resolve_settings,
        HomeAssistantError=HomeAssistantError,
        ConverseError=type("ConverseError", (Exception,), {}),
        ConversationInput=object,
        ChatLog=object,
        ConversationResult=object,
        override=lambda fn: fn,
        build_request=lambda *args, **kwargs: None,
        _messages=lambda chat_log: [],
        AuthError=type("AuthError", (Exception,), {}),
        ConnectError=type("ConnectError", (Exception,), {}),
        async_get_result_from_chat_log=lambda user_input, chat_log: None,
    )
    exec(compile(source, "<conversation.py _async_handle_message>", "exec"),
         namespace)

    class _Entity:
        entity_id = "conversation.strata"

        def __init__(self):
            self.hass = hass
            self._entry = entry

    return asyncio.run(
        namespace["_async_handle_message"](_Entity(), None, None))


def test_setup_stores_health_model_as_option():
    """The user step stores the model /health reports as the entry's
    model option, so Assist works before Configure is ever opened."""
    result = run_user_step({CONF_URL: "http://strata.test:8080"},
                           {"status": "ok", "loaded": True, "model": "m1"})
    assert result["type"] == "create_entry"
    # The model is the only option stored; the rest keep their
    # reader-side defaults.
    assert result["options"] == {CONF_MODEL: "m1"}
    assert result["data"] == {CONF_URL: "http://strata.test:8080",
                              CONF_API_KEY: None}


def test_chat_settings_falls_back_to_health_model():
    """An entry with no model option — one from before this fix, or
    one added while /health named no model — gets the model the
    coordinator last read from /health."""
    hass = _Hass()
    entry = _Entry(options={})
    _put_coordinator(hass, entry, model="m1")
    assert resolve_settings(hass, entry)["model"] == "m1"


def test_explicit_model_option_wins():  # verifier: guard-test
    """The Configure-picked option beats whatever /health reports."""
    hass = _Hass()
    entry = _Entry(options={CONF_MODEL: "m2"})
    _put_coordinator(hass, entry, model="m1")
    assert resolve_settings(hass, entry)["model"] == "m2"


def test_no_model_anywhere_still_raises():  # verifier: guard-test
    """No option and no model ever seen: the Assist turn still fails
    with the same message, naming the fix."""
    hass = _Hass()
    entry = _Entry(options={})
    _put_coordinator(hass, entry, model=None)
    with pytest.raises(HomeAssistantError) as excinfo:
        assist_turn(hass, entry)
    assert str(excinfo.value) == ASSIST_NO_MODEL_ERROR
