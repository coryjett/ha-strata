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


def test_translations_en_equals_strings():  # verifier: guard-test
    with open(PACKAGE / "strings.json", encoding="utf-8") as fh:
        strings = json.load(fh)
    with open(PACKAGE / "translations" / "en.json", encoding="utf-8") as fh:
        en = json.load(fh)
    assert en == strings, (
        "translations/en.json drifted from strings.json: Home Assistant "
        "builds one from the other and the catalog checks they agree")


def test_hacs_json_agrees_with_the_manifest():
    with open(ROOT / "hacs.json", encoding="utf-8") as fh:
        hacs = json.load(fh)
    assert hacs["name"], "hacs.json has no name"
    assert hacs["homeassistant"] == manifest()["homeassistant"], (
        "hacs.json and the manifest must name the same minimum Home "
        "Assistant release")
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


def test_no_paid_edition_word():  # verifier: guard-test
    # Built from parts, not written out, so this file cannot itself
    # become the hit the scan reports. This is one free MIT project.
    needle = "enter" + "prise"
    found = [str(path.relative_to(ROOT))
             for path, text in text_files() if needle in text.lower()]
    assert not found, f"there is no paid edition of this project: {found}"
