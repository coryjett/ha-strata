"""The repo as HACS and the Home Assistant Marketplace see it.

Both read the same files: the manifest in custom_components/strata/,
hacs.json at the repo root, the brand icons, README.md, and the
release tag named by the manifest version. These checks keep that
packaging honest — and keep the repo free of references that mean
nothing to anyone outside it: issue numbers, lab hosts and names,
edition names.

The scans skip binary files: a PNG holds the bytes of any pattern by
accident, and a screenshot has no comments to clean. They skip this
file too, which is the one place the patterns have to be spelled out.
"""

import json
import os
import pathlib
import re

ROOT = pathlib.Path(__file__).parents[1]
SELF = pathlib.Path(__file__)
PACKAGE = ROOT / "custom_components" / "strata"

# Not part of the repo: .git holds history (old commit messages are
# not this checkout's prose), and caches hold bytes of files already
# scanned where they live.
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".venv",
             "node_modules"}

# The documented Marketplace category values this integration fits.
MARKETPLACE_CATEGORIES = ["ai_voice.ai_models",
                          "computers_network.monitoring"]


def manifest():
    with open(PACKAGE / "manifest.json", encoding="utf-8") as fh:
        return json.load(fh)


def text_files():
    """(path, text) for every text file in the repo except this one."""
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            path = pathlib.Path(dirpath) / name
            if path == SELF:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue  # binary: no prose to hold a reference
            yield path, text


def test_no_issue_numbers_in_prose():
    """Issue numbers point at a tracker this repo does not have; the
    explanation they annotated stays, the number goes."""
    found = [f"{path.relative_to(ROOT)}: {match.group(0)}"
             for path, text in text_files()
             for match in re.finditer(r"#[0-9]{3}", text)]
    assert not found, (
        f"issue numbers mean nothing outside the repo that counted "
        f"them: {found}")


def test_no_lab_references():
    """No private addresses, machine names or account names from the
    lab this was developed in."""
    needles = ("cjett", "192.168.", "T630")
    found = [f"{path.relative_to(ROOT)}: {needle}"
             for path, text in text_files()
             for needle in needles if needle in text]
    assert not found, f"lab-internal names leaked into a public repo: {found}"


def test_manifest_categories_are_marketplace_values():
    categories = manifest()["categories"]
    assert isinstance(categories, list), "categories must be a list"
    assert 1 <= len(categories) <= 3, (
        f"{len(categories)} categories: the Marketplace takes one to "
        "three")
    assert len(set(categories)) == len(categories), "a category repeats"
    unknown = [c for c in categories if c not in MARKETPLACE_CATEGORIES]
    assert not unknown, (
        f"{unknown} is not a documented Marketplace category; documented "
        f"for this integration: {MARKETPLACE_CATEGORIES}")


def test_manifest_version_is_semver():  # verifier: guard-test
    version = manifest()["version"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", version), (
        f"version {version!r} is not MAJOR.MINOR.PATCH; the release tag "
        "is this with a leading v (docs/development.md)")


def test_manifest_version_matches_docs():  # verifier: guard-test
    """README.md and docs/ state the current version (docs/development.md
    gives it as the tag example); bump the manifest and the docs in step,
    or the release tag and the manifest version disagree."""
    version = manifest()["version"]
    prose = [ROOT / "README.md"] + sorted((ROOT / "docs").glob("*.md"))
    for path in prose:
        for match in re.finditer(r"\d+\.\d+\.\d+",
                                 path.read_text(encoding="utf-8")):
            assert match.group(0) == version, (
                f"{path.relative_to(ROOT)} states version "
                f"{match.group(0)}, but the manifest says {version}")


def test_manifest_version_is_0_1_3():
    """v0.1.3: the release carrying the HACS review fixes (masked API
    key fields, clearable options fields). The release tag is this
    with a leading v — docs/development.md states it both ways — and
    test_manifest_version_matches_docs keeps README.md and every doc
    in step."""
    version = manifest()["version"]
    assert version == "0.1.3", (
        f"the manifest says {version}, not 0.1.3: HACS and the tag must "
        "carry the version the review fixes shipped in")
    doc = (ROOT / "docs" / "development.md").read_text(encoding="utf-8")
    assert version in doc and ("v" + version) in doc, (
        "docs/development.md must name the manifest version bare and as "
        "the release tag")


def test_translations_en_equals_strings():  # verifier: guard-test
    with open(PACKAGE / "strings.json", encoding="utf-8") as fh:
        strings = json.load(fh)
    with open(PACKAGE / "translations" / "en.json", encoding="utf-8") as fh:
        en = json.load(fh)
    assert en == strings, (
        "translations/en.json drifted from strings.json: Home Assistant "
        "builds one from the other and the catalog checks they agree")


def test_manifest_has_no_homeassistant_key():
    """hassfest fails a custom integration whose manifest carries a
    `homeassistant` key ("Invalid manifest: not a valid option at
    'homeassistant'"): the minimum Home Assistant release is declared
    in hacs.json, and nowhere else."""
    assert "homeassistant" not in manifest(), (
        "hassfest rejects the manifest's `homeassistant` key; the "
        "minimum release belongs in hacs.json")


def test_hacs_json_agrees_with_the_manifest():  # verifier: guard-test
    with open(ROOT / "hacs.json", encoding="utf-8") as fh:
        hacs = json.load(fh)
    assert hacs["name"] == manifest()["name"], (
        "hacs.json and the manifest must name the integration the same")
    # hacs.json is the one place the minimum Home Assistant release is
    # declared (test_manifest_has_no_homeassistant_key), and the
    # fixtures in tests/fixtures/ha/ pin the platforms' code to it.
    assert re.fullmatch(r"\d{4}\.\d+\.\d+", str(hacs["homeassistant"])), (
        f"hacs.json homeassistant {hacs['homeassistant']!r} is not a "
        "Home Assistant release (YYYY.M.N)")
    assert hacs["render_readme"] is True, (
        "render_readme: HACS renders README.md as the long description")


def test_manifest_carries_the_release_fields():
    fields = manifest()
    assert fields["domain"] == "strata"
    for key in ("version", "documentation", "issue_tracker", "codeowners"):
        assert fields.get(key), f"manifest.json has no {key}"
    assert fields["codeowners"] == ["@coryjett"]
    assert fields["documentation"].startswith("https://")
    assert fields["issue_tracker"] == (
        fields["documentation"].rstrip("/") + "/issues")


def test_brand_icons_are_pngs():  # verifier: guard-test
    for name in ("icon.png", "icon@2x.png"):
        path = PACKAGE / "brand" / name
        assert path.is_file(), (
            f"brand/{name} is gone: Home Assistant shows the "
            "integration's icon from it")
        assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), (
            f"brand/{name} is not a PNG")


def test_readme_is_short_and_shows_its_images():  # verifier: guard-test
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    lines = readme.splitlines()
    assert len(lines) < 60, f"README.md is {len(lines)} lines; keep it under 60"
    for image in ("docs/images/logo.png", "docs/images/dashboard-dark.png"):
        assert image in readme, f"README.md does not reference {image}"
        assert (ROOT / image).is_file(), f"{image} is missing"


def test_entities_doc_covers_the_new_entities():
    """docs/entities.md keeps the Monitor-page groups (Live, Totals,
    Hardware, Per GPU, Experts, Cache, Last request), names every new
    entity, and documents the values that ride along as attributes
    instead of getting entities. README.md's features gain hardware and
    lifetime totals, still inside the line limit the test above keeps."""
    doc = (ROOT / "docs" / "entities.md").read_text(encoding="utf-8")
    for heading in ("### Live", "### Totals", "### Hardware",
                    "### Per GPU", "### Experts", "### Cache",
                    "### Last request"):
        assert heading in doc, f"docs/entities.md has no {heading} group"
    for name in (
            "Phase", "Context fill",
            "Total requests", "Total prompt tokens", "Total output tokens",
            "Total reused tokens", "Prompt reuse", "Draft acceptance",
            "Mean prompt tokens", "Mean output tokens", "Running since",
            "Experts in VRAM",
            "Conversation cache used", "Conversation cache evictions",
            "Conversation cache parks",
            "Conversation cache request reuse",
            "Conversation cache last event",
            "Last request duration", "Last request first token",
            "Last request decode",
            "GPU load", "GPU VRAM used", "GPU temperature", "GPU power",
            "PCIe traffic", "PCIe link", "CPU load", "RAM used",
            "Disk read", "Disk write"):
        assert name in doc, f"docs/entities.md never mentions {name}"
    for key in ("max_tokens", "elapsed_s", "reused", "experts_total",
                "expert_cache_gib", "cache_budget_gib", "gpu_mem_total_gib",
                "ram_total_gib", "gpu_power_limit_w", "last_finish",
                "last_hit_rate_pct"):
        assert key in doc, (
            f"docs/entities.md does not document {key}, which shows up "
            "as an attribute")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for bullet in ("**Lifetime totals**", "**Hardware**"):
        assert bullet in readme, f"README.md features lack {bullet}"


def test_no_paid_edition_word():  # verifier: guard-test
    # Built from parts, not written out, so this file cannot itself
    # become the hit the scan reports. This is one free MIT project.
    needle = "enter" + "prise"
    found = [str(path.relative_to(ROOT))
             for path, text in text_files() if needle in text.lower()]
    assert not found, f"there is no paid edition of this project: {found}"


def test_no_home_assistant_brand_images():  # verifier: guard-test
    """The Marketplace wants our own art: every image README.md and
    docs/ show is a local file of this repo or a badge-service image —
    never a Home Assistant brand image. (HA's own
    my.home-assistant.io/badges/ redirect badge is a call to action it
    hands every integration, not branding this project claims.)"""
    prose = ((ROOT / "README.md").read_text(encoding="utf-8")
             + "\n".join(p.read_text(encoding="utf-8")
                         for p in sorted((ROOT / "docs").glob("*.md"))))
    srcs = (re.findall(r'src="([^"]+)"', prose)
            + re.findall(r"!\[[^\]]*\]\(([^)\s]+)\)", prose))
    assert srcs, "the scan found no images at all: that is not clean"
    for src in srcs:
        if src.startswith("http"):
            ok = ("img.shields.io" in src
                  or "my.home-assistant.io/badges/" in src)
            assert ok, f"{src}: embed a badge or a local file, not a Home Assistant brand image"
        else:
            assert (ROOT / src).is_file(), f"{src} is referenced but missing"


def test_the_suite_lives_in_tests():
    """The layout move: no test file, loader or fixtures/ left at the
    repo root, everything under tests/, and the root conftest.py that
    makes plain `pytest` from the repo root work."""
    strays = ([p.name for p in ROOT.glob("test_*.py")]
              + [str(p.relative_to(ROOT))
                 for p in (ROOT / "fixtures", ROOT / "strata_client.py")
                 if p.exists()])
    assert not strays, f"these belong under tests/: {strays}"
    for name in ("test_ha_glue.py", "test_strata_client.py",
                 "test_packaging.py", "strata_client.py"):
        assert (ROOT / "tests" / name).is_file(), f"tests/{name} is missing"
    assert (ROOT / "tests" / "fixtures").is_dir(), "tests/fixtures/ is missing"
    assert (ROOT / "conftest.py").is_file(), (
        "the root conftest.py is what keeps `pytest` from the repo root "
        "finding tests/strata_client.py")
