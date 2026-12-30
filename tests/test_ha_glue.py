"""The HA glue, checked without Home Assistant.

The custom_components/strata/ package imports homeassistant, and these
checks never import it — CI installs the harness, and test_init.py
runs the package inside a real Home Assistant under it. They stay
static, or — where behaviour is the point — run the shipped functions
with stubbed Home Assistant plumbing, the pattern
test_model_default.py shares. They cover what is checkable without
it: the manifest's keys, that every .py parses,
that custom_components/strata/strings.json and that package's
translations/en.json parse and carry the config-flow errors and a
name for every sensor description, that
const.DOMAIN is the manifest domain, that the options flow names both
Assist endpoint choices, that both API key fields are password
selectors and an emptied options field clears instead of restoring
what is stored, that every BinarySensorDeviceClass, SensorDeviceClass,
SensorStateClass, EntityCategory and unit name the platforms use is
one Home Assistant has, and that the per-GPU entity plan follows the
GPU list.

They also check the conversation platform against the Home Assistant
API it is written for (fixtures/ha/: names recorded from upstream at
the HA version the platform targets, or captured live from the running
one), and the same for the AI Task platform — its names come from
fixtures/ha/ai_task.json, pinned to the release that platform is
written against. That is not paranoia — the
first version of conversation.py imported a name the conversation
package does not export and overrode a method Home Assistant never
calls, and both faults are invisible until HA loads the platform: the
ImportError arrives in the log at startup and the agent otherwise just
never answers.
"""

import ast
import asyncio
import json
import pathlib
import re

import strata_client

ROOT = pathlib.Path(__file__).parents[1]
PACKAGE = ROOT / "custom_components" / "strata"
HA_FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "ha"


def read_json(name):
    with open(PACKAGE / name, encoding="utf-8") as fh:
        return json.load(fh)


def read_root_json(name):
    with open(ROOT / name, encoding="utf-8") as fh:
        return json.load(fh)


def ha_fixture(name):
    """One recorded Home Assistant API surface (fixtures/ha/).

    Each file names the upstream source it was taken from, its sha256
    and the HA version, and lists what that module defines: __all__, a
    class's methods and attributes, or a module's top-level names.
    """
    with open(HA_FIXTURES / name, encoding="utf-8") as fh:
        return json.load(fh)


def test_manifest_keys():
    manifest = read_json("manifest.json")
    assert manifest["domain"] == "strata"
    assert manifest["name"] == "Strata"
    assert manifest["config_flow"] is True
    assert manifest["iot_class"] == "local_polling"
    assert manifest["integration_type"] == "service"
    assert manifest["requirements"] == []
    assert "conversation" in manifest["dependencies"]
    assert manifest["version"]
    # No `homeassistant` key: hassfest rejects it for custom
    # integrations (test_packaging pins that). The minimum release the
    # platforms are written against — the release fixtures/ha/ records
    # its names from — is declared in hacs.json instead.
    assert "homeassistant" not in manifest
    # hassfest's manifest order: `domain`, `name`, then the rest
    # alphabetical (json.load keeps the file's order).
    keys = list(manifest)
    assert keys == ["domain", "name"] + sorted(keys[2:]), (
        f"manifest keys are not in hassfest's order: {keys}")


def test_every_module_compiles():
    sources = sorted(PACKAGE.rglob("*.py"))
    assert len(sources) >= 8, (
        f"only {len(sources)} .py files under {PACKAGE}: the package lost "
        "modules, and a scan of nothing is not green")
    for path in sources:
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_strings_and_translations_parse_and_carry_errors():
    for name in ("strings.json", "translations/en.json"):
        strings = read_json(name)
        for section in ("config", "options"):
            errors = strings[section]["error"]
            assert "cannot_connect" in errors, f"{name}: {section} has no cannot_connect"
            assert "auth_failed" in errors, f"{name}: {section} has no auth_failed"


def test_strings_cover_every_flow_step():
    strings = read_json("strings.json")
    assert "user" in strings["config"]["step"]
    for step in ("init", "custom", "model", "assist"):
        assert step in strings["options"]["step"], (
            f"strings.json options has no {step} step")


def test_selector_translations_are_top_level():
    """hassfest's config-flow schema has no `selector` under `options`
    ("not a valid option at 'options.selector'"): selector option
    translations are a TOP-LEVEL section, sibling of config, options
    and entity. Inside each selector entry the labels live under the
    plural `options` — the schema's keys are choices/options/
    unit_of_measurement/fields, and the singular `option` is rejected
    ("not a valid option, did you mean 'options'?"). Both files are
    checked; test_packaging keeps them identical."""
    for name in ("strings.json", "translations/en.json"):
        strings = read_json(name)
        assert "selector" not in strings["options"], (
            f"{name}: selector translations under options are rejected "
            "by hassfest — they belong at the top level")
        assert "selector" in strings, (
            f"{name} has no top-level selector section")
        for key, labels in (("assist_endpoint", {"strata", "custom"}),
                            ("llm_api", {"assist", "none"})):
            entry = strings["selector"][key]
            assert "option" not in entry, (
                f"{name}: selector.{key} labels sit under the singular "
                "'option'; hassfest wants the plural 'options'")
            assert set(entry["options"]) == labels, (
                f"{name}: top-level selector.{key}.options does not label "
                "exactly the choices the flow offers")


def test_custom_step_url_is_a_description_placeholder():
    """hassfest rejects URLs in translation strings ("the string should
    not contain URLs, please use description placeholders instead"),
    so the example base URL in the custom step's description is a
    placeholder the flow fills through description_placeholders.
    test_packaging keeps the two files identical, so checking the
    description in strings.json covers both."""
    desc = (read_json("strings.json")["options"]["step"]["custom"]
            ["data_description"]["custom_base_url"])
    assert "://" not in desc, (
        f"custom_base_url still embeds a URL: {desc!r}")
    placeholders = set(re.findall(r"\{(\w+)\}", desc))
    assert placeholders, (
        "custom_base_url's example belongs in a placeholder the flow "
        "supplies, not inline")
    flow = (PACKAGE / "config_flow.py").read_text(encoding="utf-8")
    assert "description_placeholders" in flow, (
        "config_flow.py must pass description_placeholders to the custom "
        "step's form")
    for placeholder in placeholders:
        assert f'"{placeholder}"' in flow, (
            f"config_flow.py never supplies the {placeholder!r} "
            "placeholder the description references")


def test_const_domain_matches_manifest():
    tree = ast.parse((PACKAGE / "const.py").read_text(encoding="utf-8"))
    domains = [node.value.value for node in ast.walk(tree)
               if isinstance(node, ast.Assign)
               and isinstance(node.targets[0], ast.Name)
               and node.targets[0].id == "DOMAIN"
               and isinstance(node.value, ast.Constant)]
    assert domains == [read_json("manifest.json")["domain"]]


def test_options_flow_names_both_endpoint_choices():
    # The choices live in const, are offered by the options flow, and
    # are labelled in strings.json — all three must name both.
    tree = ast.parse((PACKAGE / "const.py").read_text(encoding="utf-8"))
    scalars = {}
    choices_names = None
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign)
                and isinstance(node.targets[0], ast.Name)):
            continue
        name = node.targets[0].id
        if name in ("ENDPOINT_STRATA", "ENDPOINT_CUSTOM") and isinstance(
                node.value, ast.Constant):
            scalars[name] = node.value.value
        if name == "ENDPOINT_CHOICES" and isinstance(node.value, ast.List):
            choices_names = [element.id
                             for element in node.value.elts
                             if isinstance(element, ast.Name)]
    assert scalars == {"ENDPOINT_STRATA": "strata",
                       "ENDPOINT_CUSTOM": "custom"}
    assert choices_names == ["ENDPOINT_STRATA", "ENDPOINT_CUSTOM"]

    flow = (PACKAGE / "config_flow.py").read_text(encoding="utf-8")
    assert "ENDPOINT_CHOICES" in flow and "ENDPOINT_CUSTOM" in flow

    selector = read_json("strings.json")["selector"]
    assert set(selector["assist_endpoint"]["options"]) == {"strata", "custom"}


# --- the flow masks its keys, and an emptied field clears -------------

_MISSING = object()


def const_values():
    """const.py's scalars, read from the file: the flow steps extracted
    below look these names up in their exec namespace, and the
    assertions use the values the integration ships with."""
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


def extract(module, kind, name):
    """The source of one def of `kind` named `name` in a package
    module, exactly as shipped — the pattern test_model_default.py
    uses to run shipped flow code without Home Assistant."""
    source = (PACKAGE / module).read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, kind) and node.name == name:
            return ast.get_source_segment(source, node)
    raise AssertionError(f"{module} has no {kind.__name__} {name}")


class _TextSelectorType:
    """Stub of homeassistant.helpers.selector.TextSelectorType."""

    TEXT = "text"
    PASSWORD = "password"


class _TextSelectorConfig:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class _TextSelector:
    def __init__(self, config):
        self.config = config


class _Required:
    """Stub of vol.Required / vol.Optional: records what the step
    asked for, so the schema stub below can model what the flow
    manager hands the step back as user_input."""

    required = True

    def __init__(self, name, default=_MISSING, description=None):
        self.name = name
        self.default = default
        self.description = description


class _Optional(_Required):
    required = False


class _Schema:
    """Stub of vol.Schema. `submit` is the flow manager's pass over
    the form's answer: the frontend submits an optional text field the
    user left empty as absent, and voluptuous re-applies a `default=`
    over an absent field — restoring exactly what the user cleared —
    while a `suggested_value` was only ever shown in the form."""

    def __init__(self, schema):
        self.schema = schema

    def submit(self, form):
        answer = {}
        for field, _validator in self.schema.items():
            if field.name in form:
                answer[field.name] = form[field.name]
            elif field.required:
                raise AssertionError(
                    f"{field.name} is required but the form did not send it")
            elif field.default is not _MISSING:
                answer[field.name] = field.default
        return answer


class _Vol:
    Schema = _Schema
    Required = _Required
    Optional = _Optional

    @staticmethod
    def All(*validators):
        return validators

    @staticmethod
    def Coerce(target):
        return target

    @staticmethod
    def Range(**limits):
        return None

    @staticmethod
    def In(choices):
        return choices


def flow_namespace(extra):
    """The names the extracted config_flow.py steps look up: the
    shipped constants, stubs for the schema helpers, the selectors and
    the client seams, plus whatever the calling test adds (its
    list_models stub, say). The three form steps are exec'd as
    shipped; the flow object and the rest of the plumbing are the
    test's."""
    namespace = dict(
        CONST,
        vol=_Vol,
        TextSelector=_TextSelector,
        TextSelectorConfig=_TextSelectorConfig,
        TextSelectorType=_TextSelectorType,
        get_health=lambda *args: {},
        UrllibSession=lambda: None,
        AuthError=type("AuthError", (Exception,), {}),
        ConnectError=type("ConnectError", (Exception,), {}),
    )
    namespace.update(extra)
    for step in ("async_step_user", "async_step_custom", "async_step_assist"):
        source = extract("config_flow.py", ast.AsyncFunctionDef, step)
        exec(compile(source, f"<config_flow.py {step}>", "exec"), namespace)
    return namespace


def test_api_key_fields_are_password_selectors_and_never_prefilled():
    """The HACS review: an API key field is a TextSelector of type
    PASSWORD, so the form masks the key, and the custom step must not
    carry the stored key as a schema default — a default is re-applied
    over an emptied field, so the key would come back on every submit
    and ride along to a base URL the user just changed."""
    stored_key = "sk-" + "stored" + "-4f9c"

    forms = {}

    class _Flow:
        # With no user_input neither step reaches hass or the entry;
        # the custom step reads only these two attributes to build
        # its suggested values.
        _custom_base_url = "https://llm.example.test/v1"
        _custom_api_key = stored_key

        def async_show_form(self, **kwargs):
            forms[kwargs["step_id"]] = kwargs
            return {"type": "form", **kwargs}

    namespace = flow_namespace({})
    asyncio.run(namespace["async_step_user"](_Flow(), None))
    asyncio.run(namespace["async_step_custom"](_Flow(), None))

    fields = {}
    for step in ("user", "custom"):
        for field, validator in forms[step]["data_schema"].schema.items():
            fields[(step, field.name)] = (field, validator)

    for step, key in (("user", CONST["CONF_API_KEY"]),
                      ("custom", CONST["CONF_CUSTOM_API_KEY"])):
        assert (step, key) in fields, f"the {step} step has no {key} field"
        field, validator = fields[(step, key)]
        assert isinstance(validator, _TextSelector), (
            f"the {step} step's {key} is not a TextSelector: the form "
            "would show the key in the clear")
        assert validator.config.kwargs.get("type") is (
            _TextSelectorType.PASSWORD), (
            f"the {step} step's {key} TextSelector is not type PASSWORD")
        assert field.default is _MISSING, (
            f"the {step} step still carries {key} as a schema default: "
            "an emptied key field would come back prefilled")

    # The companion field shows the same half of the fix: the stored
    # base URL is still prefilled, but as a suggested_value the form
    # displays — never as a schema default the flow re-applies over an
    # emptied field.
    url_field, _url_validator = fields[
        ("custom", CONST["CONF_CUSTOM_BASE_URL"])]
    assert url_field.default is _MISSING, (
        "the custom step carries the base URL as a schema default")
    assert url_field.description == {
        "suggested_value": "https://llm.example.test/v1"}, (
        "the custom step must suggest the stored base URL through "
        "description=, not default it")


def test_emptied_options_fields_are_cleared_not_restored():
    """From options holding a custom key and a prompt: submitting the
    custom step with the key emptied validates the new base URL
    without the stored key and saves options with no custom key, and
    submitting the assist step with the prompt emptied saves options
    with no prompt. The frontend submits an emptied optional field as
    absent — _Schema.submit models what the flow manager then hands
    the step, defaults and all."""
    stored_key = "sk-" + "stored" + "-4f9c"
    stored_prompt = "Answer briefly."
    old_url = "https://old.example.test/v1"
    new_url = "https://new.example.test/v1"

    class _Entry:
        def __init__(self):
            self.data = {CONST["CONF_URL"]: "http://strata.test:8080",
                         CONST["CONF_API_KEY"]: None}
            self.options = {
                CONST["CONF_ASSIST_ENDPOINT"]: CONST["ENDPOINT_CUSTOM"],
                CONST["CONF_CUSTOM_BASE_URL"]: old_url,
                CONST["CONF_CUSTOM_API_KEY"]: stored_key,
                CONST["CONF_PROMPT"]: stored_prompt,
                CONST["CONF_MODEL"]: "m1",
            }

    class _FlowHass:
        async def async_add_executor_job(self, func, *args):
            return func(*args)

    listed = []

    def fake_list_models(base, session, key):
        listed.append((base, key))
        return ["m1"]

    forms = {}
    entry = _Entry()

    class _Flow:
        hass = _FlowHass()

        def __init__(self):
            self._entry = entry
            self._endpoint = CONST["ENDPOINT_CUSTOM"]
            self._poll_interval = 15
            self._model = "m1"
            self._custom_base_url = old_url
            self._custom_api_key = stored_key
            self._models = []
            self.saved = None

        def async_show_form(self, **kwargs):
            forms[kwargs["step_id"]] = kwargs
            return {"type": "form", **kwargs}

        async def async_step_model(self):
            # The custom step hands over to the model step; what this
            # test pins is what the custom step validated and what the
            # assist step saved.
            return {"type": "next", "step": "model"}

        def async_create_entry(self, *, title, data):
            self.saved = data
            return {"type": "create_entry", "data": data}

    namespace = flow_namespace({"list_models": fake_list_models})
    flow = _Flow()

    asyncio.run(namespace["async_step_custom"](flow, None))
    # The user changes the base URL and empties the key field: the
    # emptied optional field arrives absent.
    answer = forms["custom"]["data_schema"].submit(
        {CONST["CONF_CUSTOM_BASE_URL"]: new_url})
    asyncio.run(namespace["async_step_custom"](flow, answer))
    assert listed == [(new_url, None)], (
        f"the custom step validated {listed}: the emptied key must "
        f"validate {new_url!r} with no key, not the stored one")

    asyncio.run(namespace["async_step_assist"](flow, None))
    # The prompt emptied the same way; the required fields as typed.
    answer = forms["assist"]["data_schema"].submit({
        CONST["CONF_LLM_API"]: CONST["LLM_API_ASSIST"],
        CONST["CONF_MAX_TOKENS"]: 256,
        CONST["CONF_TEMPERATURE"]: 0.5,
    })
    asyncio.run(namespace["async_step_assist"](flow, answer))

    saved = flow.saved
    assert saved is not None, "the assist step never saved the options"
    assert CONST["CONF_CUSTOM_API_KEY"] not in saved, (
        "the emptied custom key is still in the saved options")
    assert CONST["CONF_PROMPT"] not in saved, (
        "the emptied prompt is still in the saved options")
    # What the user did set survives.
    assert saved[CONST["CONF_CUSTOM_BASE_URL"]] == new_url
    assert saved[CONST["CONF_ASSIST_ENDPOINT"]] == CONST["ENDPOINT_CUSTOM"]
    assert saved[CONST["CONF_MODEL"]] == "m1"
    # The assist step's three required fields, exactly as typed: the
    # popped prompt must not take the values the user set with it.
    assert saved[CONST["CONF_LLM_API"]] == CONST["LLM_API_ASSIST"]
    assert saved[CONST["CONF_MAX_TOKENS"]] == 256
    assert saved[CONST["CONF_TEMPERATURE"]] == 0.5


def test_conversation_round_cap_is_ten():
    # The brief: at most 10 tool-call rounds.
    tree = ast.parse((PACKAGE / "const.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Assign)
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == "MAX_TOOL_ROUNDS"):
            assert node.value.value == 10
            break
    else:
        raise AssertionError("const.py has no MAX_TOOL_ROUNDS")


# --- the conversation platform against Home Assistant's own API --------

def conversation_tree():
    return ast.parse((PACKAGE / "conversation.py").read_text(encoding="utf-8"))


def agent_class(tree):
    """The ConversationEntity subclass conversation.py defines."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and any(
                isinstance(base, ast.Name)
                and base.id == "ConversationEntity" for base in node.bases):
            return node
    raise AssertionError(
        "conversation.py defines no ConversationEntity subclass: Home "
        "Assistant offers an Assist agent only as a conversation entity")


def attributes_of(tree, name):
    """Every attribute read or written on the local variable `name`."""
    return {node.attr for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name) and node.value.id == name}


def test_the_recorded_api_surface_is_the_declared_version():  # verifier: guard-test
    """Every guard below checks the platform against a recorded Home
    Assistant release. If a fixture is from a different one than
    hacs.json declares, the guard proves nothing, so say which release
    and which bytes each came from — and check they agree."""
    declared = read_root_json("hacs.json")["homeassistant"]
    for name in ("conversation_exports.json", "conversation_entity.json",
                 "chat_log.json", "llm_helper.json"):
        fixture = ha_fixture(name)
        assert fixture["homeassistant"] == declared, (
            f"{name} records HA {fixture['homeassistant']} but "
            f"hacs.json requires {declared}")
        assert f"/{fixture['homeassistant']}/" in fixture["source"], (
            f"{name}: {fixture['source']} is not pinned to the release "
            "it claims, so the names in it could move under this test")
        assert len(fixture["sha256"]) == 64, (
            f"{name}: no digest of the upstream file these names came "
            "from")


def test_conversation_imports_only_names_ha_exports():
    """homeassistant.components.conversation has no AssistPipelineResult:
    importing it raises ImportError, the platform fails to load, and
    there is no Assist agent. Checked against that module's recorded
    __all__ rather than remembered names."""
    fixture = ha_fixture("conversation_exports.json")
    exported = set(fixture["names"])
    assert len(exported) >= 20, (
        f"only {len(exported)} exported names recorded: the fixture is "
        "trimmed or wrong, and this check would pass on anything")

    imported = [alias.name
                for node in ast.walk(conversation_tree())
                if isinstance(node, ast.ImportFrom)
                and node.module == "homeassistant.components.conversation"
                for alias in node.names]
    assert imported, (
        "conversation.py imports nothing from homeassistant.components."
        "conversation: it cannot be an Assist agent")
    unknown = sorted(set(imported) - exported)
    assert not unknown, (
        f"homeassistant.components.conversation exports no {unknown} at "
        f"HA {fixture['homeassistant']} ({fixture['source']}); it exports "
        f"{sorted(exported)}")


def test_the_agent_overrides_the_methods_ha_calls():
    """A conversation agent implements _async_handle_message (or
    async_process) — Home Assistant calls nothing else on it. The first
    version here defined async_handle_async, which no Home Assistant
    ever calls: the platform loaded and then did nothing, on every turn."""
    fixture = ha_fixture("conversation_entity.json")
    interface = set(fixture["methods"])
    defined = [node.name for node in agent_class(conversation_tree()).body
               if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]

    assert "_async_handle_message" in defined, (
        "conversation.py must override _async_handle_message(user_input, "
        f"chat_log); the interface is {sorted(interface)}")
    assert "supported_languages" in defined, (
        "ConversationEntity.supported_languages is abstract: leaving it out "
        "makes the entity un-instantiable")
    for name in defined:
        if name in interface or name == "__init__":
            continue
        assert name.startswith("_"), (
            f"{name} is not on ConversationEntity at HA "
            f"{fixture['homeassistant']} ({fixture['source']}): Home "
            f"Assistant would never call it — the interface is "
            f"{sorted(interface)}")


def test_the_chat_log_is_only_used_through_its_own_api():
    """Home Assistant opens the turn's chat log; the agent reads it and
    extends it. Every attribute used on it must be one ChatLog has, it
    must not build a log of its own, and the turn must end with the
    ConversationResult the pipeline reads back."""
    fixture = ha_fixture("chat_log.json")
    have = set(fixture["methods"]) | set(fixture["attrs"])
    tree = conversation_tree()

    used = attributes_of(tree, "chat_log")
    assert used, "conversation.py never touches the chat log"
    unknown = sorted(used - have)
    assert not unknown, (
        f"ChatLog has no {unknown} at HA {fixture['homeassistant']} "
        f"({fixture['source']}); it has {sorted(have)}")

    built = [ast.unparse(node) for node in ast.walk(tree)
             if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == "ChatLog"]
    assert not built, (
        f"the agent constructs a ChatLog ({built}); Home Assistant owns "
        "the turn's log")

    results = [node for node in ast.walk(tree)
               if isinstance(node, ast.Call)
               and isinstance(node.func, ast.Name)
               and node.func.id == "async_get_result_from_chat_log"]
    assert results, (
        "_async_handle_message must return "
        "async_get_result_from_chat_log(user_input, chat_log) — that is "
        "the ConversationResult the pipeline reads")


def test_llm_helper_names_exist():
    """The tool-call objects handed to the chat log come from
    homeassistant.helpers.llm; a name that module does not define is an
    AttributeError in the middle of a turn."""
    fixture = ha_fixture("llm_helper.json")
    names = set(fixture["names"])
    used = attributes_of(conversation_tree(), "llm")
    assert used, "conversation.py uses no llm.* name"
    unknown = sorted(used - names)
    assert not unknown, (
        f"homeassistant.helpers.llm defines no {unknown} at HA "
        f"{fixture['homeassistant']} ({fixture['source']})")


def test_no_names_home_assistant_does_not_have():
    """The names the first version of this platform invented, each of
    which would have raised (or quietly done nothing) at runtime."""
    text = (PACKAGE / "conversation.py").read_text(encoding="utf-8")
    for name in ("AssistPipelineResult", "async_handle_async",
                 "async_process_user_input",
                 "async_process_conversation_result", "async_get_tools",
                 "async_handle_tool_calls", "llm_process_end", "history",
                 # the older name of ConverseError, gone from this package
                 "ConversationError"):
        assert name not in text, f"conversation.py still uses {name}"


# --- the AI Task platform against Home Assistant's own API --------------

def ai_task_tree():
    return ast.parse((PACKAGE / "ai_task.py").read_text(encoding="utf-8"))


def ai_task_entity_class(tree):
    """The AITaskEntity subclass ai_task.py defines."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and any(
                isinstance(base, ast.Name)
                and base.id == "AITaskEntity" for base in node.bases):
            return node
    raise AssertionError(
        "ai_task.py defines no AITaskEntity subclass: Home Assistant "
        "offers an AI Task only as an ai_task entity")


def call_kwargs(tree, func_name):
    """The keyword names of every call to `func_name`."""
    return {keyword.arg for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name) and node.func.id == func_name
            for keyword in node.keywords if keyword.arg}


def test_ai_task_names_exist():
    """Every Home Assistant name ai_task.py imports, overrides or reads
    off a Home Assistant class must exist in the surface recorded in
    fixtures/ha/ai_task.json — an ImportError or AttributeError here is
    invisible until HA loads the platform, exactly the conversation.py
    bug above. The fixture pins tag 2026.11.3 and repeats the digests of
    the same files at the manifest's minimum (2026.11.0, fetched and
    byte-identical); checking the digests agree is what lets the
    manifest minimum keep its AI Task."""
    fixture = ha_fixture("ai_task.json")
    assert fixture["homeassistant"] == "2026.11.3", (
        "ai_task.json must pin the release the platform is written "
        "against")
    for path, source in fixture["sources"].items():
        assert f"/{fixture['homeassistant']}/" in source["url"], (
            f"{path}: {source['url']} is not pinned to the release it "
            "claims, so the names in it could move under this test")
        assert len(source["sha256"]) == 64, (
            f"{path}: no digest of the upstream file these names came "
            "from")
    minimum = fixture["sources_at_manifest_minimum"]
    assert set(minimum) <= set(fixture["sources"])
    for path, digest in minimum.items():
        assert digest == fixture["sources"][path]["sha256"], (
            f"{path} differs between the pinned release and the "
            "manifest's minimum: that minimum no longer holds for the "
            "AI Task platform, and manifest.json must move up")

    tree = ai_task_tree()

    exports = set(fixture["exports"])
    assert len(exports) >= 20, (
        f"only {len(exports)} exported names recorded: the fixture is "
        "trimmed or wrong, and this check would pass on anything")
    imported = [alias.name
                for node in ast.walk(tree)
                if isinstance(node, ast.ImportFrom)
                and node.module == "homeassistant.components.ai_task"
                for alias in node.names]
    assert imported, (
        "ai_task.py imports nothing from homeassistant.components."
        "ai_task: it cannot be an AI Task platform")
    unknown = sorted(set(imported) - exports)
    assert not unknown, (
        f"homeassistant.components.ai_task exports no {unknown} at HA "
        f"{fixture['homeassistant']}; it exports {sorted(exports)}")

    # The chat log the override is handed comes from the conversation
    # package, whose surface is recorded at the manifest minimum.
    conversation_imports = [
        alias.name for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and node.module == "homeassistant.components.conversation"
        for alias in node.names]
    assert "ChatLog" in conversation_imports, (
        "_async_generate_data(task, chat_log) is handed a conversation "
        "ChatLog; the override must name that type")
    conv_unknown = sorted(
        set(conversation_imports)
        - set(ha_fixture("conversation_exports.json")["names"]))
    assert not conv_unknown, (
        f"homeassistant.components.conversation exports no "
        f"{conv_unknown} at the manifest's minimum")

    # Features named off the enum must be members it has.
    features = set(fixture["features"])
    used_features = ha_attr_names(
        (PACKAGE / "ai_task.py").read_text(encoding="utf-8"),
        "AITaskEntityFeature")
    assert used_features, (
        "ai_task.py names no AITaskEntityFeature member: an entity "
        "without GENERATE_DATA answers no task, and the scan finding "
        "nothing is not the same as being clean")
    unknown = sorted(used_features - features)
    assert not unknown, (
        f"AITaskEntityFeature has no {unknown} at HA "
        f"{fixture['homeassistant']}; it has {sorted(features)}")

    # The entity must override what Home Assistant actually calls.
    entity_methods = set(fixture["entity_methods"])
    defined = [node.name for node in ai_task_entity_class(tree).body
               if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    assert fixture["reference"]["entity_method"] in defined, (
        "an AI Task entity answers ai_task.generate_data by overriding "
        "_async_generate_data(task, chat_log), the way ollama/ai_task."
        f"py does; the interface is {sorted(entity_methods)}")
    for name in defined:
        if name in entity_methods or name == "__init__":
            continue
        assert name.startswith("_"), (
            f"{name} is not on AITaskEntity at HA "
            f"{fixture['homeassistant']}: Home Assistant would never "
            f"call it — the interface is {sorted(entity_methods)}")

    def have(section):
        return set(fixture[section]["fields"]) | set(fixture[section]["methods"])

    task_attrs = attributes_of(tree, "task")
    assert task_attrs, "ai_task.py never reads the GenDataTask it is given"
    unknown = sorted(task_attrs - have("GenDataTask"))
    assert not unknown, (
        f"GenDataTask has no {unknown} at HA {fixture['homeassistant']}; "
        f"it has {sorted(have('GenDataTask'))}")

    result_kwargs = call_kwargs(tree, "GenDataTaskResult")
    assert result_kwargs, (
        "ai_task.py never returns a GenDataTaskResult — that is the task "
        "result the service reads back")
    unknown = sorted(result_kwargs - have("GenDataTaskResult"))
    assert not unknown, (
        f"GenDataTaskResult takes no {unknown} at HA "
        f"{fixture['homeassistant']}; it takes "
        f"{sorted(have('GenDataTaskResult'))}")

    attachment_attrs = attributes_of(tree, "attachment")
    assert attachment_attrs, (
        "ai_task.py never touches an attachment: an AI Task with "
        "SUPPORT_ATTACHMENTS that ignores task.attachments answers from "
        "the instructions alone")
    unknown = sorted(attachment_attrs - have("Attachment"))
    assert not unknown, (
        f"conversation.Attachment has no {unknown} at HA "
        f"{fixture['homeassistant']}; it has {sorted(have('Attachment'))}")

    chat_log_attrs = attributes_of(tree, "chat_log")
    assert chat_log_attrs, "ai_task.py never touches the chat log"
    unknown = sorted(chat_log_attrs - have("ChatLog"))
    assert not unknown, (
        f"ChatLog has no {unknown} at HA {fixture['homeassistant']}; it "
        f"has {sorted(have('ChatLog'))}")
    built = [ast.unparse(node) for node in ast.walk(tree)
             if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == "ChatLog"]
    assert not built, (
        f"the AI Task entity constructs a ChatLog ({built}); Home "
        "Assistant owns the task's log")

    # The entity's name comes from strings.json/en.json through the
    # translation key; a key with no entry renders as a blank name.
    keys = {node.value.value for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "_attr_translation_key"
            and isinstance(node.value, ast.Constant)}
    assert keys, (
        "the entity sets no _attr_translation_key: with has_entity_name "
        "its name would be blank in the UI")
    strings = read_json("strings.json")
    english = read_json("translations/en.json")
    assert strings["entity"] == english["entity"], (
        "strings.json and translations/en.json no longer carry identical "
        "entity sections")
    for name, section in (("strings.json", strings), ("en.json", english)):
        ai_tasks = section["entity"].get("ai_task", {})
        for key in keys:
            assert ai_tasks.get(key, {}).get("name"), (
                f"{name}: entity.ai_task has no name for {key}")

    # The guard's own teeth: a feature Home Assistant does not have must
    # be rejected by this very check, not pass through it.
    assert "TELEPORT" not in features, (
        "TELEPORT slipped into the feature list, so the guard would "
        "pass on the very bug it exists to catch")
    assert ha_attr_names("x = AITaskEntityFeature.TELEPORT",
                         "AITaskEntityFeature") == {"TELEPORT"}


def test_platforms_include_ai_task():
    """The setup module must forward the ai_task platform, or the entity
    never exists no matter what ai_task.py defines."""
    tree = ast.parse((PACKAGE / "__init__.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Assign)
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == "PLATFORMS"
                and isinstance(node.value, ast.List)):
            platforms = [element.value for element in node.value.elts]
            break
    else:
        raise AssertionError("__init__.py has no PLATFORMS list")
    assert "ai_task" in platforms, f"PLATFORMS is {platforms}"
    assert "conversation" in platforms, (
        "the Assist agent stopped being forwarded while we were at it")


# --- the API key reaches every request --------------------------------

def client_call_sites(tree, names):
    """Every call that reaches one of `names`, including the Home
    Assistant idiom of handing the function to async_add_executor_job."""
    sites = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        targets = [node.func] + list(node.args)
        if any(isinstance(target, ast.Name) and target.id in names
               for target in targets):
            sites.append(node)
    return sites


def test_the_api_key_rides_on_health_and_metrics():
    """Review follow-up: the key was collected by the user step and then
    never sent. A Strata started with an API key answers 401 to a
    keyless /health, so the flow reported auth_failed for a correct key
    and the entry could never be created; the coordinator would have
    left every entity unavailable for the same reason."""
    checked = 0
    for module in ("coordinator.py", "config_flow.py"):
        tree = ast.parse((PACKAGE / module).read_text(encoding="utf-8"))
        sites = client_call_sites(tree, ("get_health", "get_metrics"))
        assert sites, f"{module} never calls get_health / get_metrics"
        for site in sites:
            text = ast.unparse(site)
            assert "api_key" in text, f"{module}: {text} drops the API key"
            checked += 1
    assert checked >= 3, (
        f"only {checked} polling call sites examined; the coordinator "
        "polls /health and /metrics and the config flow validates once")


# --- the core stays core, and the entities match the values ------------

def summarize_keys():
    """The key set the core's summarize() returns, read from the core."""
    tree = ast.parse((PACKAGE / "strata_client.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "summarize":
            for inner in ast.walk(node):
                if isinstance(inner, ast.Return) \
                        and isinstance(inner.value, ast.Dict):
                    return [element.value for element in inner.value.keys]
    raise AssertionError("the core defines no summarize() returning a dict")


def entity_descriptions(module):
    """{key: unit} for every static *EntityDescription in one platform
    file: module string constants resolved to their value, imported HA
    names and enum attributes kept as their source text (the recorded
    HA surface checks those), f-string keys skipped — the per-GPU
    descriptions are built at setup and checked by their own test."""
    tree = ast.parse((PACKAGE / module).read_text(encoding="utf-8"))
    scalars = {}
    for node in tree.body:
        if (isinstance(node, ast.Assign)
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Constant)):
            scalars[node.targets[0].id] = node.value.value
    imported = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.ImportFrom) and node.module
                and node.module.startswith("homeassistant")):
            imported |= {alias.asname or alias.name
                         for alias in node.names}

    found = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id.endswith("EntityDescription")):
            continue
        kwargs = {keyword.arg: keyword.value for keyword in node.keywords}
        assert "key" in kwargs, f"{module}: a description has no key="
        key = kwargs["key"]
        if isinstance(key, ast.JoinedStr):
            # The per-GPU descriptions are built at setup from the GPU
            # list, so they have no literal key to check here;
            # test_per_gpu_sensors_follow_the_gpu_list covers them.
            continue
        assert isinstance(key, ast.Constant), (
            f"{module}: a description has no literal key= — the entity's "
            "value lookup cannot be checked")
        key = key.value
        assert key not in found, f"{module}: two descriptions for {key}"

        unit = kwargs.get("native_unit_of_measurement")
        if isinstance(unit, ast.Name):
            assert unit.id in scalars or unit.id in imported, (
                f"{module}: {unit.id} is neither a constant of this "
                "module nor imported from Home Assistant")
            found[key] = scalars.get(unit.id, unit.id)
        elif isinstance(unit, ast.Attribute):
            # A unit named through an HA enum class, e.g.
            # UnitOfInformation.GIBIBYTES — the class and member are
            # checked against the recorded surface by
            # test_device_classes_and_units_exist.
            found[key] = ast.unparse(unit)
        elif isinstance(unit, ast.Constant):
            found[key] = unit.value
        else:
            found[key] = None
    assert found, f"{module} declares no entity descriptions"
    return found


def test_the_core_imports_no_homeassistant():
    """The brief says it in capitals: strata_client.py has no
    homeassistant imports. That is what lets the suite run the file the
    integration actually ships, harness or not — CI installs the HA test
    harness, but the loader and these checks never import the package;
    one HA import there and a harness-free run of the core is
    uncollectable, so the core is untested off-CI."""
    tree = ast.parse((PACKAGE / "strata_client.py").read_text(encoding="utf-8"))
    imported = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imported += [node.module or ""] * len(node.names)
    home_assistant = [name for name in imported
                      if name.split(".")[0] == "homeassistant"]
    assert not home_assistant, (
        f"custom_components/strata/strata_client.py imports "
        f"{home_assistant}: the core has to stay importable without "
        "Home Assistant")


def attribute_only_keys():
    """sensor.py's ATTRIBUTE_KEYS literal as {polled key: host sensor
    key}: summarize() values shown as attributes of another sensor
    instead of entities of their own."""
    tree = ast.parse((PACKAGE / "sensor.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if (isinstance(node, ast.Assign)
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == "ATTRIBUTE_KEYS"
                and isinstance(node.value, ast.Dict)):
            return {key.value: value.value
                    for key, value in zip(node.value.keys,
                                          node.value.values)}
    raise AssertionError("sensor.py defines no ATTRIBUTE_KEYS dict")


def test_every_summarize_key_is_exactly_one_entity():
    """The brief: binary sensors `up` and `busy`, a sensor for every
    other polled key — except the values shown as attributes of a
    sensor (ATTRIBUTE_KEYS) and the `gpus` list, which becomes one
    entity set per GPU. The key set summarize() returns and the
    descriptions built from it live in three files that drift apart
    silently — a key with no entity and no attribute is a value polled
    and never shown, an entity with no key is a permanent unknown."""
    keys = summarize_keys()
    assert len(keys) >= 55, (
        f"summarize() returns only {len(keys)} keys: the brief adds 42 "
        "to the original 17")
    binary = entity_descriptions("binary_sensor.py")
    sensors = entity_descriptions("sensor.py")
    attribute_only = attribute_only_keys()
    assert sorted(binary) == ["busy", "up"], (
        f"binary_sensor.py covers {sorted(binary)}, the brief says up and "
        "busy")
    assert "gpus" in keys, "summarize() no longer returns the per-GPU list"
    assert set(attribute_only) <= set(keys), (
        f"sensor.py hangs {sorted(set(attribute_only) - set(keys))} off "
        "summarize() keys that are never polled")
    assert sorted(sensors) == sorted(
        set(keys) - {"up", "busy", "gpus"} - set(attribute_only)), (
        f"sensor.py covers {sorted(sensors)} but summarize() returns "
        f"{sorted(keys)}")
    # The brief names which sensor each attribute-only value rides on;
    # a host that is not itself a sensor would hang it on nothing.
    assert attribute_only == {
        "max_tokens": "phase",
        "elapsed_s": "phase",
        "reused": "phase",
        "experts_total": "experts_in_vram",
        "expert_cache_gib": "experts_in_vram",
        "cache_budget_gib": "cache_used_gib",
        "gpu_mem_total_gib": "gpu_mem_used_gib",
        "ram_total_gib": "ram_used_gib",
        "gpu_power_limit_w": "gpu_power_w",
        "last_finish": "last_duration_s",
        "last_hit_rate_pct": "last_duration_s",
    }, "sensor.py's ATTRIBUTE_KEYS no longer match the brief's pairs"
    assert set(attribute_only.values()) <= set(sensors), (
        f"ATTRIBUTE_KEYS hosts {sorted(set(attribute_only.values()) - set(sensors))} "
        "have no sensor to ride on")


def test_numeric_sensors_carry_their_units():
    """tok/s, MiB and tokens, per the brief — a rate rendered without a
    unit is a number the dashboard cannot read."""
    sensors = entity_descriptions("sensor.py")
    expected = {"tok_s": "tok/s", "tok_s_mean": "tok/s",
                "prefill_tok_s_mean": "tok/s", "vram_free_mib": "MiB",
                "prompt_tokens": "tokens", "generated": "tokens",
                "max_context": "tokens"}
    wrong = {key: sensors.get(key) for key, want in expected.items()
             if sensors.get(key) != want}
    assert not wrong, f"these sensors do not carry the unit the brief names: {wrong}"


# --- the new sensors: translations, HA names, the per-GPU plan --------

def sensor_translation_keys():
    """Every translation_key the static sensor descriptions name."""
    tree = ast.parse((PACKAGE / "sensor.py").read_text(encoding="utf-8"))
    keys = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id.endswith("EntityDescription")):
            continue
        for keyword in node.keywords:
            if (keyword.arg == "translation_key"
                    and isinstance(keyword.value, ast.Constant)):
                keys.append(keyword.value.value)
    return keys


def entity_categories():
    """{key: EntityCategory member name or None} for the static sensor
    descriptions, read off each description's entity_category=."""
    tree = ast.parse((PACKAGE / "sensor.py").read_text(encoding="utf-8"))
    found = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id.endswith("EntityDescription")):
            continue
        kwargs = {keyword.arg: keyword.value for keyword in node.keywords}
        key = kwargs.get("key")
        if not isinstance(key, ast.Constant):
            continue
        category = kwargs.get("entity_category")
        if category is None:
            found[key.value] = None
        else:
            assert (isinstance(category, ast.Attribute)
                    and isinstance(category.value, ast.Name)
                    and category.value.id == "EntityCategory"), (
                "sensor.py: an entity_category that is not an "
                "EntityCategory member")
            found[key.value] = category.attr
    assert found, "sensor.py declares no entity descriptions"
    return found


def test_primary_and_diagnostic_split():
    """The brief: totals, experts and the rest of the hardware block are
    diagnostic, but context fill, phase, the GPU load/VRAM/temperature/
    power aggregates, CPU and RAM stay primary — the numbers worth
    glancing at must not hide behind the UI's diagnostic toggle. The
    per-GPU sets are covered by their own test."""
    categories = entity_categories()
    primary = ["context_fill_pct", "phase", "gpu_util_pct",
               "gpu_mem_used_gib", "gpu_temp_c", "gpu_power_w",
               "cpu_pct", "ram_used_gib"]
    wrong = {key: categories.get(key) for key in primary
             if categories.get(key) is not None}
    assert not wrong, (
        f"these must stay primary sensors, no entity_category: {wrong}")
    diagnostic = [key for key in categories
                  if key.startswith(("total_", "avg_"))
                  or key in ("reuse_pct", "draft_accept_pct", "since",
                             "experts_in_vram", "pcie_mb_s", "pcie_link",
                             "disk_read_mb_s", "disk_write_mb_s")]
    assert len(diagnostic) >= 14, (
        f"only {len(diagnostic)} totals/experts/secondary-hardware keys: "
        "the brief adds all of them")
    missing = sorted(key for key in diagnostic
                     if categories.get(key) != "DIAGNOSTIC")
    assert not missing, (
        f"these must be EntityCategory.DIAGNOSTIC: {missing}")


def test_new_sensor_descriptions_have_translations():
    """Every static sensor description names its entity through a
    translation key; a key strings.json or en.json does not carry
    renders as a blank name in the UI. The two files must stay
    identical (the brief). The per-GPU descriptions carry a literal
    name with the GPU index in it instead, so they need no key."""
    keys = sensor_translation_keys()
    assert len(keys) >= 45, (
        f"only {len(keys)} translation keys: the brief adds 30 sensors "
        "to the original 15")
    strings = read_json("strings.json")
    english = read_json("translations/en.json")
    assert strings["entity"] == english["entity"], (
        "strings.json and translations/en.json no longer carry identical "
        "entity sections")
    for name, section in (("strings.json", strings), ("en.json", english)):
        sensors = section["entity"]["sensor"]
        missing = sorted(set(keys) - set(sensors))
        assert not missing, f"{name} entity.sensor has no entry for {missing}"
        unnamed = sorted(key for key in set(keys) & set(sensors)
                         if not sensors[key].get("name"))
        assert not unnamed, f"{name}: {unnamed} have no name"


def ha_attr_names(source, cls):
    """Every ClassName.<NAME> used in one source string."""
    return {node.attr
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name) and node.value.id == cls}


def test_device_classes_and_units_exist():  # verifier: guard-test
    """Every device class, state class, entity category and unit the
    sensor platform names must exist in Home Assistant at the minimum
    release hacs.json declares: naming a member the enum lacks raises
    AttributeError while the platform is imported, HA logs an
    ImportError and the entry never sets up — the binary-sensor fix on
    this repo was exactly that bug.
    Checked against the recorded upstream surfaces (fixtures/ha/
    sensor_enums.json and const_units.json), not from memory.
    tests/test_init.py now proves the same thing live — a member the
    enum lacks leaves the entry out of LOADED inside the harness's
    Home Assistant — but that half runs only where CI installed the
    harness; this mirror is the half that runs everywhere."""
    declared = read_root_json("hacs.json")["homeassistant"]
    enums = ha_fixture("sensor_enums.json")
    consts = ha_fixture("const_units.json")
    for fixture in (enums, consts):
        assert fixture["homeassistant"] == declared, (
            f"records HA {fixture['homeassistant']} but hacs.json "
            f"requires {declared}")
        assert f"/{fixture['homeassistant']}/" in fixture["source"], (
            f"{fixture['source']} is not pinned to the release it claims, "
            "so the names in it could move under this test")
        assert len(fixture["sha256"]) == 64, (
            "no digest of the upstream file these names came from")
    assert len(enums["device_classes"]) >= 25, (
        "sensor_enums.json is trimmed or wrong, and this check would "
        "pass on anything")
    assert len(enums["state_classes"]) >= 3 and \
        len(consts["units"]["UnitOfInformation"]) >= 10

    source = (PACKAGE / "sensor.py").read_text(encoding="utf-8")
    unknown = []
    used = ha_attr_names(source, "SensorDeviceClass")
    assert used, (
        "sensor.py names no SensorDeviceClass member: the scan found "
        "nothing, which is not the same as being clean")
    unknown += [f"SensorDeviceClass.{n}"
                for n in used - set(enums["device_classes"])]
    used = ha_attr_names(source, "SensorStateClass")
    assert used, "sensor.py names no SensorStateClass member at all"
    unknown += [f"SensorStateClass.{n}"
                for n in used - set(enums["state_classes"])]
    unknown += [f"EntityCategory.{n}"
                for n in ha_attr_names(source, "EntityCategory")
                - set(consts["entity_categories"])]
    for cls, members in consts["units"].items():
        unknown += [f"{cls}.{n}"
                    for n in ha_attr_names(source, cls) - set(members)]
    assert not unknown, (
        f"Home Assistant {declared} has no {sorted(unknown)}: sensor.py "
        f"would fail to import ({enums['source']}, {consts['source']})")
    # The guard's own teeth: % is a unit, not a sensor device class —
    # exactly the kind of name this fixture exists to reject.
    assert "PERCENTAGE" not in enums["device_classes"], (
        "PERCENTAGE slipped into the device-class list, so the guard "
        "would pass on the very bug it exists to catch")


def run_gpu_plan():
    """sensor.py's GPU_METRICS and gpu_sensor_descriptions, extracted by
    AST and run with stubbed Home Assistant names: they touch no other
    HA API, so the suite can execute the real per-GPU plan builder.
    The stubbed description reads as a dict for the checks below and by
    attribute, like the real dataclass, for StrataGpuSensor."""
    source = (PACKAGE / "sensor.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    wanted = {"GPU_METRICS", "gpu_sensor_descriptions"}
    chunks = []
    for node in tree.body:
        name = (node.targets[0].id
                if isinstance(node, ast.Assign)
                and isinstance(node.targets[0], ast.Name)
                else getattr(node, "name", None))
        if name in wanted:
            chunks.append(ast.get_source_segment(source, node))
    assert len(chunks) == 2, (
        "sensor.py no longer defines GPU_METRICS and "
        "gpu_sensor_descriptions for this check to run")

    class _AnyAttr:
        def __getattr__(self, name):
            return name

    class _Description:
        """Stands in for SensorEntityDescription: the checks below read
        the built descriptions as dicts, while StrataGpuSensor reads
        .key off them like off the real dataclass."""
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

        def get(self, name, default=None):
            return self.__dict__.get(name, default)

        def __getitem__(self, name):
            return self.__dict__[name]

    namespace = {
        "SensorEntityDescription": _Description,
        "SensorDeviceClass": _AnyAttr(),
        "SensorStateClass": _AnyAttr(),
        "EntityCategory": _AnyAttr(),
        "UnitOfInformation": _AnyAttr(),
        "UnitOfTemperature": _AnyAttr(),
        "UnitOfPower": _AnyAttr(),
        "PERCENTAGE": "%",
    }
    exec(compile("\n".join(chunks), "<sensor.py gpu plan>", "exec"),
         namespace)
    return namespace["gpu_sensor_descriptions"], namespace["GPU_METRICS"]


def run_gpu_sensor_class():
    """sensor.py's StrataGpuSensor, extracted by AST and run with
    stubbed bases: native_value and extra_state_attributes touch only
    the coordinator dict and the GPU entry, so the suite can call the
    real per-GPU value lookup without Home Assistant."""
    source = (PACKAGE / "sensor.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "StrataGpuSensor":
            chunk = ast.get_source_segment(source, node)
            break
    else:
        raise AssertionError("sensor.py has no StrataGpuSensor class")

    class StrataEntity:
        """Stub of coordinator.py's base: keeps what native_value
        reads, the coordinator, and nothing else."""
        def __init__(self, coordinator, key):
            self.coordinator = coordinator

    class SensorEntity:
        pass

    namespace = {"StrataEntity": StrataEntity, "SensorEntity": SensorEntity}
    exec(compile(chunk, "<sensor.py StrataGpuSensor>", "exec"), namespace)
    return namespace["StrataGpuSensor"]


def test_per_gpu_sensors_follow_the_gpu_list():
    """Two GPUs in the live capture give two sets of per-GPU sensors
    with the index in the name, and every one of them reads its GPU's
    value out of the coordinator dict — not unknown, which is what the
    broken index lookup made all eight read; a Strata with no
    hardware.gpus (None or an empty list) gives none."""
    metrics_body = json.loads(
        (pathlib.Path(__file__).parent / "fixtures" / "live" /
         "metrics.json").read_text(encoding="utf-8"))["response"]
    raw_gpus = {gpu["index"]: gpu for gpu in metrics_body["hardware"]["gpus"]}
    capture = strata_client.summarize({}, metrics_body)["gpus"]
    assert len(capture) == 2, (
        "the live capture must carry two GPUs for this test to mean "
        "anything")

    plan, metrics = run_gpu_plan()
    assert len(metrics) == 4, (
        "the brief names four per-GPU sensors: load, VRAM, temperature, "
        "power")
    built = plan(capture)
    assert len(built) == 2 * len(metrics)
    names = sorted(description["name"] for description, _, _ in built)
    assert names == sorted(
        f"GPU {index} {suffix}"
        for index in (0, 1)
        for _, suffix, _, _ in metrics), (
        f"per-GPU entity names {names} lack the GPU index or the brief's "
        "labels")
    assert {field for _, _, field in built} == {
        "util", "mem_used", "temp", "power"}
    # The brief: per-GPU sets are diagnostic, a multi-GPU box would
    # otherwise crowd the device page.
    assert all(description.get("entity_category") == "DIAGNOSTIC"
               for description, _, _ in built), (
        "per-GPU descriptions are not all EntityCategory.DIAGNOSTIC")

    # The values themselves, through the real sensor class: each one
    # re-finds its GPU, by the index in its name, in the coordinator
    # dict — the review found every one reading unknown because the
    # lookup used a field the entries did not carry.
    sensor_cls = run_gpu_sensor_class()

    class Coordinator:
        def __init__(self, data):
            self.data = data

    expected = {
        "util": lambda gpu: gpu["util"],
        "mem_used": lambda gpu: round(gpu["mem_used"] / 2**30, 1),
        "temp": lambda gpu: gpu["temp"],
        "power": lambda gpu: gpu["power"],
    }
    coordinator = Coordinator(strata_client.summarize({}, metrics_body))
    made = {}
    for description, gpu, field in built:
        made[description["name"]] = (
            sensor_cls(coordinator, description, gpu, field), field)
    for name, (sensor, field) in made.items():
        index = int(name.split()[1])
        want = expected[field](raw_gpus[index])
        assert sensor.native_value == want, (
            f"{name} reads {sensor.native_value!r}, not the capture's {want!r}")
        attrs = sensor.extra_state_attributes
        assert attrs["name"] == raw_gpus[index]["name"]
        assert attrs["power_limit"] == raw_gpus[index]["power_limit"]

    # A later poll moves the values: the sensor reads the coordinator's
    # current dict, not the first-poll entry it was built from (which
    # only stays around for the attributes).
    repoll = json.loads(json.dumps(metrics_body))
    repoll["hardware"]["gpus"][0]["util"] = raw_gpus[0]["util"] + 11
    coordinator.data = strata_client.summarize({}, repoll)
    assert made["GPU 0 load"][0].native_value == raw_gpus[0]["util"] + 11

    assert plan([]) == []
    assert plan(None) == []


# --- the binary sensor device classes are ones HA has ------------------

def binary_sensor_device_class_names(source):
    """Every BinarySensorDeviceClass.<NAME> used in one source string."""
    return {node.attr
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "BinarySensorDeviceClass"}


def test_binary_sensor_device_classes_exist_in_ha():
    """BinarySensorDeviceClass.ACTIVITY does not exist in Home
    Assistant. Naming a member the enum does not have raises AttributeError
    while the platform is being imported, HA logs an ImportError, the
    config entry lands in setup_error, and no sensor — and no Assist
    agent — is ever created. Every class name the component's sources name
    is checked against the members captured live from HA 2026.11.3
    (fixtures/ha/binary_sensor_device_classes.json), not from memory."""
    fixture = ha_fixture("binary_sensor_device_classes.json")
    have = set(fixture["members"])
    assert len(have) >= 25, (
        f"only {len(have)} members recorded: the fixture is trimmed or "
        "wrong, and this check would pass on anything")
    assert f"/{fixture['homeassistant']}/" in fixture["source"], (
        "binary_sensor_device_classes.json is not pinned to the release "
        "it claims, so the names in it could move under this test")
    assert len(fixture["sha256"]) == 64, (
        "no digest of the upstream file these members came from")

    used = set()
    for path in sorted(PACKAGE.rglob("*.py")):
        used |= binary_sensor_device_class_names(
            path.read_text(encoding="utf-8"))
    assert used, (
        "no BinarySensorDeviceClass.<NAME> in any component source: the "
        "scan found nothing, which is not the same as being clean")
    unknown = sorted(used - have)
    assert not unknown, (
        f"BinarySensorDeviceClass has no {unknown} at HA "
        f"{fixture['homeassistant']} ({fixture['source']}); it has "
        f"{sorted(have)}")


def test_the_device_class_helper_flags_a_name_ha_lacks():  # verifier: guard-test
    """Watch the guard fail on a deliberately broken input (the false-green
    rule): the exact line that broke the load must come back out of
    the helper and miss the fixture list, or the check above is green
    because it examined nothing."""
    bad = binary_sensor_device_class_names(
        "device_class=BinarySensorDeviceClass.ACTIVITY,")
    assert bad == {"ACTIVITY"}
    have = set(ha_fixture("binary_sensor_device_classes.json")["members"])
    assert not bad & have, (
        "ACTIVITY slipped into the fixture list, so the guard would pass "
        "on the very bug it exists to catch")


def test_a_failed_poll_raises_update_failed():
    """A poll that never answered must make the entities unavailable,
    never zero: both error types map onto UpdateFailed, and the only
    success path is summarize() of the two bodies."""
    tree = ast.parse((PACKAGE / "coordinator.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) \
                and node.name == "_async_update_data":
            break
    else:
        raise AssertionError("coordinator.py has no _async_update_data")

    handlers = [handler for handler in ast.walk(node)
                if isinstance(handler, ast.ExceptHandler)
                and getattr(handler.type, "id", "") in ("AuthError",
                                                        "ConnectError")]
    assert len(handlers) == 2, (
        f"_async_update_data catches {len(handlers)} of the core's two "
        "error types")
    for handler in handlers:
        raised = [ast.unparse(call) for call in ast.walk(handler)
                  if isinstance(call, ast.Call)
                  and getattr(call.func, "id", "") == "UpdateFailed"]
        assert raised, (
            f"except {handler.type.id} does not raise UpdateFailed, so a "
            "failed poll would report values instead of unavailable")

    returns = [inner for inner in ast.walk(node)
               if isinstance(inner, ast.Return) and inner.value is not None]
    assert len(returns) == 1 and ast.unparse(returns[0].value).startswith(
        "summarize("), (
        "_async_update_data must return summarize(health, metrics) and "
        "nothing else — any other value is a zero where a poll failed")
