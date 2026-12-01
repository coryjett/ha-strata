"""The example dashboard, checked against the integration it shows.

examples/dashboard.yaml is what users paste into Home Assistant, so it
has to keep matching the package: every entity id it names is one the
integration creates, and every card is a core card — the example must
work on a stock Home Assistant, with nothing from HACS.

The expected ids are derived the way Home Assistant names them, never
hard-coded: the description tuples in sensor.py and binary_sensor.py
give each entity's translation_key, strings.json gives the name that
key translates to, and the DeviceInfo name in coordinator.py is the
device every entity of an entry hangs off. So adding, removing or
renaming an entity fails this test until the example follows. The
platform modules import homeassistant and cannot be imported here, so
their tuples are read from the source with ast.
"""

import ast
import json
import pathlib
import re

import yaml

ROOT = pathlib.Path(__file__).parents[1]
PACKAGE = ROOT / "custom_components" / "strata"
DASHBOARD = ROOT / "examples" / "dashboard.yaml"

# The card types the example may use: all four ship with Home
# Assistant. A section's own type (grid) is not a card and is not in
# this set.
CORE_CARD_TYPES = {"tile", "history-graph", "heading", "markdown"}

# The three sections the example shows, matching the sample screenshot
# minus the hardware column, whose gauges are not core cards and whose
# entities are not this integration's.
SECTIONS = ("Status", "Throughput, 24 h", "Memory & cache")


def slugify(text):
    """Home Assistant's entity-id slug: lowercase words joined by
    underscores."""
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def description_keys(module, var):
    """(key, translation_key) for every EntityDescription in the tuple
    `var` of the platform module `module`, read from its source."""
    tree = ast.parse((PACKAGE / module).read_text(encoding="utf-8"))
    for node in tree.body:
        if not (isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == var
                        for t in node.targets)):
            continue
        entries = []
        for call in node.value.elts:
            kwargs = {kw.arg: kw.value for kw in call.keywords}
            key = kwargs["key"].value
            translation_key = kwargs.get("translation_key")
            assert translation_key is not None, (
                f"{module}: the {key!r} description has no "
                "translation_key, so its entity is not named by "
                "strings.json and this test cannot name its id")
            entries.append((key, translation_key.value))
        assert entries, f"{module}: {var} is empty"
        return entries
    raise AssertionError(f"{module} has no {var} tuple at module level")


def device_name():
    """The DeviceInfo name in coordinator.py: the device every entity
    of an entry is created under."""
    tree = ast.parse((PACKAGE / "coordinator.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call)
                and getattr(node.func, "id", "") == "DeviceInfo"):
            for kw in node.keywords:
                if kw.arg == "name":
                    return kw.value.value
    raise AssertionError("coordinator.py has no DeviceInfo(name=...)")


def expected_entity_ids():
    """Every entity id the integration creates for an entry whose
    device is named as coordinator.py names it: the slugified device
    name, then the slugified name each translation_key maps to."""
    with open(PACKAGE / "strings.json", encoding="utf-8") as fh:
        entity_names = json.load(fh)["entity"]
    prefix = slugify(device_name())
    ids = set()
    for module, var, domain in (
        ("sensor.py", "SENSOR_DESCRIPTIONS", "sensor"),
        ("binary_sensor.py", "BINARY_SENSOR_DESCRIPTIONS", "binary_sensor"),
    ):
        for key, translation_key in description_keys(module, var):
            name = entity_names[domain][translation_key]["name"]
            ids.add(f"{domain}.{prefix}_{slugify(name)}")
    return ids


def dashboard():
    with open(DASHBOARD, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def cards(config):
    """Every card of every section of every view, recursing into any
    stack card so nothing can hide a custom card inside it."""
    for view in config["views"]:
        for section in view["sections"]:
            stack = list(section["cards"])
            while stack:
                card = stack.pop()
                yield card
                stack.extend(card.get("cards", []))


def entity_refs(card):
    """The entity ids a card names: `entity:` and `entities:` entries,
    bare strings or mapping form."""
    if "entity" in card:
        yield card["entity"]
    for ref in card.get("entities", []):
        yield ref if isinstance(ref, str) else ref["entity"]


def test_dashboard_yaml_parses():
    config = dashboard()
    assert config.get("views"), (
        "examples/dashboard.yaml has no views: it is not a dashboard "
        "config")


def test_every_named_entity_is_one_the_integration_creates():
    used = set()
    for card in cards(dashboard()):
        used.update(entity_refs(card))
    assert used, "the example names no entities at all: that is not green"
    unknown = used - expected_entity_ids()
    assert not unknown, (
        f"the example names entities the integration does not create: "
        f"{sorted(unknown)}")


def test_only_core_card_types():
    types = {card["type"] for card in cards(dashboard())}
    assert types, "the example has no cards"
    non_core = sorted(types - CORE_CARD_TYPES)
    assert not non_core, (
        f"{non_core} is not a core card: the example must paste into a "
        f"stock Home Assistant (allowed: {sorted(CORE_CARD_TYPES)})")


def test_the_three_section_headings_exist():
    headings = [card["heading"] for card in cards(dashboard())
                if card["type"] == "heading"]
    assert len(headings) == len(SECTIONS), (
        f"the example has {len(headings)} section headings {headings}, "
        f"expected one each for {list(SECTIONS)}")
    for heading in SECTIONS:
        assert heading in headings, (
            f"no section heading {heading!r}: the example shows {headings}")
