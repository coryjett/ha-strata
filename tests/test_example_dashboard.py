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

The suite's only dependency is pytest (docs/development.md: `pip
install pytest`), so the YAML is read by the strict block-YAML subset
reader below, not by PyYAML: full-line comments, block mappings and
sequences, plain scalars and folded (`>-`) scalars. Anything outside
that subset raises instead of being guessed at, so the example cannot
drift into syntax this reader would silently misread.
"""

import ast
import json
import pathlib
import re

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


_KEY = re.compile(r"([A-Za-z][A-Za-z0-9_]*)(: ?(.*))?$")

# Scalars starting with these are quoted, anchored, aliased or flow
# style in YAML: outside the subset, so they raise rather than reach
# the assertions as mangled strings.
_SPECIAL = "\"'|&*?>[{"


class _BlockYaml:
    """Reader for the block-YAML subset examples/dashboard.yaml uses:
    full-line comments, block mappings and sequences, plain scalars
    and folded (`>-`) scalars. Scalars come back as strings; anything
    else raises ValueError."""

    def __init__(self, text):
        self.lines = []
        for number, raw in enumerate(text.splitlines(), 1):
            lead = raw[: len(raw) - len(raw.lstrip(" \t"))]
            if "\t" in lead:
                raise ValueError(f"line {number}: tab used to indent")
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            if " #" in raw:
                raise ValueError(
                    f"line {number}: inline comment, outside the subset")
            self.lines.append((number, raw))
        self.i = 0

    def parse(self):
        value = self._block(-1)
        if self.i != len(self.lines):
            raise ValueError(
                f"line {self.lines[self.i][0]}: trailing content")
        return value

    def _indent(self):
        raw = self.lines[self.i][1]
        return len(raw) - len(raw.lstrip(" "))

    def _special(self, number, value):
        if value[:1] in _SPECIAL:
            raise ValueError(
                f"line {number}: {value!r} starts a quoted or flow "
                "scalar, outside the subset")

    def _block(self, parent_indent):
        if self.i >= len(self.lines):
            raise ValueError("file ends where a block was expected")
        if self._indent() <= parent_indent:
            raise ValueError(
                f"line {self.lines[self.i][0]}: block is not indented "
                "past its key")
        if self.lines[self.i][1].lstrip().startswith("- "):
            return self._seq(self._indent())
        return self._map(self._indent())

    def _seq(self, indent):
        items = []
        while (self.i < len(self.lines) and self._indent() == indent
                and self.lines[self.i][1].lstrip().startswith("- ")):
            number, raw = self.lines[self.i]
            body = raw.lstrip()[2:]
            if not body:
                raise ValueError(f"line {number}: bare '-' entry")
            # Rewrite the dash line so the entry reads as a node at
            # its own column; the node then ends at the first line
            # not indented past the dash.
            self.lines[self.i] = (number, " " * (indent + 2) + body)
            if body.startswith("- "):
                items.append(self._seq(indent + 2))
            elif _KEY.match(body):
                items.append(self._map(indent + 2))
            else:
                self._special(number, body)
                items.append(body)
                self.i += 1
        return items

    def _map(self, indent):
        node = {}
        while self.i < len(self.lines) and self._indent() == indent:
            number, raw = self.lines[self.i]
            match = _KEY.match(raw.strip())
            if not match:
                raise ValueError(
                    f"line {number}: {raw.strip()!r} is not a "
                    "key: value pair")
            key, colon, value = match.groups()
            if key in node:
                raise ValueError(f"line {number}: duplicate key {key!r}")
            self.i += 1
            if colon is None or not value:
                node[key] = self._block(indent)
            elif value == ">-":
                node[key] = self._folded(indent, number)
            else:
                self._special(number, value)
                node[key] = value
        return node

    def _folded(self, parent_indent, number):
        parts = []
        while self.i < len(self.lines) and self._indent() > parent_indent:
            parts.append(self.lines[self.i][1].strip())
            self.i += 1
        if not parts:
            raise ValueError(f"line {number}: empty folded scalar")
        return " ".join(parts)


def dashboard():
    return _BlockYaml(DASHBOARD.read_text(encoding="utf-8")).parse()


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
