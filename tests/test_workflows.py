"""The CI itself: .github/workflows/validate.yml and tests.yml.

GitHub Actions does not run here, so these checks are the only guard
the pipelines have: both files must parse and carry the pieces the
pipelines are made of — HACS validation and hassfest on every push
and pull request plus nightly (the catalog and the actions move under
commits that did not touch this repo), the suite on Python 3.14 with
the harness pinned in requirements_test.txt, the root pytest.ini
that puts the harness's async fixtures in pytest-asyncio's auto
mode, and the tests/conftest.py that prunes the harness plugin's
autouse fixtures, at every scope, out of the static half's fixture
closures (test_tests_conftest_skips_the_harness_plugin_fixtures).

PyYAML is not an option: the dev install docs/development.md
documents is plain pytest — no Home Assistant, and no PyYAML, which
only the CI harness drags in — and a module-level `import yaml`
stopped the whole suite at collection in a venv without it. The
workflows are read by parse_yaml() below instead, a block-YAML reader
for exactly the subset they use: comments, nested block mappings,
block sequences, empty values (`push:`), the flow mapping `{}`, and
quoted or bare scalars. test_the_parser_reads_the_workflow_subset
keeps that reader honest.
"""

import ast
import configparser
import pathlib

ROOT = pathlib.Path(__file__).parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"

# The one pin requirements_test.txt carries; the harness pins the Home
# Assistant release CI runs the suite against.
HARNESS_PIN = "pytest-homeassistant-custom-component==0.13.375"


# ---------------------------------------------------------------------------
# parse_yaml(): the block-YAML reader the checks below run on.
#
# Scope is the subset the two workflow files use — anything else in
# these files raises rather than guesses, so a construct the reader
# mis-handles fails a check loudly instead of parsing into nonsense.
# `on:` stays the string GitHub reads it as (PyYAML's YAML 1.1 habit
# of turning it into True is gone with PyYAML).

def _strip_comment(line):
    """Drop a `# ...` comment; a `#` inside quotes or mid-word is text."""
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line


def _yaml_lines(text):
    """(indent, content) for every content line, comments and blanks out."""
    lines = []
    for raw in text.splitlines():
        content = _strip_comment(raw.lstrip())
        if content:
            lines.append((len(raw) - len(raw.lstrip()), content))
    return lines


def _split_entry(content):
    """`key: value` -> (key, value); `key:` -> (key, None); else None."""
    quote = None
    for i, ch in enumerate(content):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == ":":
            if i + 1 == len(content):
                return content[:i].strip(), None
            if content[i + 1] in " \t":
                rest = content[i + 2:].strip()
                return content[:i].strip(), rest or None
    return None


def _scalar(text):
    if text == "{}":  # the flow empty mapping, e.g. `permissions: {}`
        return {}
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    return text


def _is_item(content):
    """A block-sequence line: `-` alone or `- ...`."""
    return content == "-" or content.startswith("- ")


def _parse_block(lines, pos, indent):
    if _is_item(lines[pos][1]):
        return _parse_seq(lines, pos, indent)
    return _parse_map(lines, pos, indent)


def _parse_map(lines, pos, indent):
    mapping = {}
    while pos < len(lines):
        ind, content = lines[pos]
        if ind < indent or _is_item(content):
            break
        if ind > indent:
            raise AssertionError(f"unexpected indent at {content!r}")
        entry = _split_entry(content)
        if entry is None:
            raise AssertionError(f"not a `key: value` line: {content!r}")
        key, value = entry
        pos += 1
        if value is not None:
            mapping[key] = _scalar(value)
        elif pos < len(lines) and lines[pos][0] > indent:
            mapping[key], pos = _parse_block(lines, pos, lines[pos][0])
        else:
            mapping[key] = None
    return mapping, pos


def _parse_seq(lines, pos, indent):
    seq = []
    while (pos < len(lines) and lines[pos][0] == indent
           and _is_item(lines[pos][1])):
        rest = lines[pos][1][1:]
        text = rest.lstrip()
        pos += 1
        if not text:
            if pos < len(lines) and lines[pos][0] > indent:
                value, pos = _parse_block(lines, pos, lines[pos][0])
            else:
                value = None
        elif _split_entry(text) is None and not _is_item(text):
            value = _scalar(text)
        else:
            # `- key: value` opens a mapping at the column after the
            # dash; the item's later lines align with that column.
            col = indent + 1 + (len(rest) - len(text))
            lines.insert(pos, (col, text))
            value, pos = _parse_block(lines, pos, col)
        seq.append(value)
    return seq, pos


def parse_yaml(text):
    lines = _yaml_lines(text)
    if not lines:
        raise AssertionError("the document has no content")
    if lines[0][0] != 0:
        raise AssertionError("the first content line is indented")
    value, pos = _parse_block(lines, 0, 0)
    if pos != len(lines):
        raise AssertionError(f"{lines[pos][1]!r} sits outside any block")
    return value


def load(name):
    path = WORKFLOWS / name
    assert path.is_file(), f"{path.relative_to(ROOT)} is missing"
    workflow = parse_yaml(path.read_text(encoding="utf-8"))
    assert isinstance(workflow, dict), f"{name} is not a YAML mapping"
    return workflow


def triggers(workflow):
    """The `on:` section."""
    assert "on" in workflow, "the workflow has no `on:` section"
    return workflow["on"]


def steps(workflow, job_name):
    jobs = workflow["jobs"]
    assert job_name in jobs, f"no {job_name} job: {sorted(jobs)}"
    return jobs[job_name]["steps"]


def run_lines(workflow):
    return [str(step.get("run", ""))
            for job in workflow["jobs"].values()
            for step in job["steps"]]


def test_the_parser_reads_the_workflow_subset():  # verifier: guard-test
    """parse_yaml() is the only YAML the suite has, so the checks below
    are only as good as it is: this sample exercises every construct
    the two workflow files use — comments, empty values, `{}`, a
    sequence of mappings opened inline, quoted and bare scalars."""
    sample = '''
# leading comment
name: Sample
on:   # trailing comment
  push:
  schedule:
    - cron: "0 0 * * *"
permissions: {}
jobs:
  build:
    steps:
      - uses: "actions/setup-python@v5"
        with:
          python-version: "3.14"
      - run: pytest -q
'''
    assert parse_yaml(sample) == {
        "name": "Sample",
        "on": {"push": None, "schedule": [{"cron": "0 0 * * *"}]},
        "permissions": {},
        "jobs": {"build": {"steps": [
            {"uses": "actions/setup-python@v5",
             "with": {"python-version": "3.14"}},
            {"run": "pytest -q"},
        ]}},
    }


def test_both_workflows_parse():
    for name in ("validate.yml", "tests.yml"):
        workflow = load(name)
        assert workflow.get("name"), f"{name} has no name"
        assert workflow.get("jobs"), f"{name} declares no jobs"
    assert load("validate.yml")["name"] == "Validate", (
        "the brief names the validation workflow `Validate`")


def test_validate_yml_has_the_four_triggers():
    fired = triggers(load("validate.yml"))
    for trigger in ("push", "pull_request", "workflow_dispatch"):
        assert trigger in fired, f"validate.yml does not run on {trigger}"
    assert fired.get("schedule") == [{"cron": "0 0 * * *"}], (
        "validate.yml must re-check nightly: HACS, the catalog and the "
        "actions move under commits that did not touch this repo")


def test_validate_yml_grants_no_permissions():
    assert load("validate.yml").get("permissions") == {}, (
        "permissions: {} — the actions read the repo themselves, so the "
        "job token needs no scope")


def test_hacs_step_validates_integrations_and_ignores_nothing():
    hacs = [step for step in steps(load("validate.yml"), "validate-hacs")
            if str(step.get("uses", "")).startswith("hacs/action@")]
    assert len(hacs) == 1, (
        f"exactly one hacs/action step is expected, found {len(hacs)}")
    step = hacs[0]
    assert step.get("name") == "HACS validation", (
        'the brief names the step "HACS validation"')
    assert step["uses"] == "hacs/action@main", (
        "the HACS docs pin the action to @main")
    with_ = step.get("with", {})
    assert with_.get("category") == "integration", (
        "this repo is an integration; that is the category HACS checks")
    assert "ignore" not in with_, (
        "no ignore input: the action's default checks must all pass")


def test_hassfest_runs_after_the_checkout():
    uses = [str(step.get("uses", ""))
            for step in steps(load("validate.yml"), "hassfest")]
    assert "actions/checkout@v4" in uses, (
        "hassfest validates the repo, so it needs it checked out first")
    assert "home-assistant/actions/hassfest@master" in uses
    assert (uses.index("home-assistant/actions/hassfest@master")
            > uses.index("actions/checkout@v4")), (
        "hassfest runs against the checkout, so it comes after it")


def test_tests_yml_runs_on_push_and_pull_request():
    fired = triggers(load("tests.yml"))
    for trigger in ("push", "pull_request"):
        assert trigger in fired, f"tests.yml does not run on {trigger}"


def test_tests_yml_sets_up_python_314():
    versions = [step["with"]["python-version"]
                for job in load("tests.yml")["jobs"].values()
                for step in job["steps"]
                if str(step.get("uses", "")).startswith("actions/setup-python@")
                and "python-version" in step.get("with", {})]
    assert versions == ["3.14"], (
        f"the suite runs on Python 3.14, exactly once; found {versions}")


def test_tests_yml_installs_the_pinned_harness_and_runs_pytest():
    runs = run_lines(load("tests.yml"))
    assert any("pip install" in line and "requirements_test.txt" in line
               for line in runs), (
        "tests.yml installs the harness from requirements_test.txt")
    assert any(line.strip() == "pytest -q" for line in runs), (
        "tests.yml runs the suite with pytest -q")
    raw = (WORKFLOWS / "tests.yml").read_text(encoding="utf-8")
    assert HARNESS_PIN in raw, (
        "tests.yml must name the harness pin it installs, so the pin "
        "cannot drift out of the pipeline's sight")


def test_requirements_test_txt_is_that_one_pin():
    text = (ROOT / "requirements_test.txt").read_text(encoding="utf-8")
    pins = [line.strip() for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")]
    assert pins == [HARNESS_PIN], (
        f"requirements_test.txt is that one pin — the harness pins Home "
        f"Assistant itself; found {pins}")


def test_pytest_ini_gives_the_harness_asyncio_auto_mode():
    """Every pytest-homeassistant-custom-component fixture is async:
    without pytest-asyncio in auto mode each test errors with
    PytestRemovedIn9Warning ("requested an async fixture ... with no
    plugin or hook that handled it"), which is how the first CI run of
    the suite died. The harness expects this exact pair."""
    ini = configparser.ConfigParser()
    assert ini.read(ROOT / "pytest.ini"), (
        "the repo-root pytest.ini is missing or empty")
    options = ini["pytest"]
    assert options["asyncio_mode"] == "auto", (
        "asyncio_mode = auto: the harness's async fixtures need "
        "pytest-asyncio's auto mode")
    assert options["asyncio_default_fixture_loop_scope"] == "function", (
        "asyncio_default_fixture_loop_scope = function: one fresh event "
        "loop per test, which is what the harness expects")


def test_tests_conftest_skips_the_harness_plugin_fixtures():
    """pytest-homeassistant-custom-component registers autouse fixtures
    (verify_cleanup, configure_event_loop, enable_event_loop_debug,
    skip_stop_scripts, reset_globals, fail_on_log_exception,
    disable_http_server, ...) for EVERY test in the session, and they
    police Home Assistant test hygiene — lingering HA tasks, timers,
    threads and socket attempts, the UTC default timezone, HA's own
    globals — against machinery the static half of this suite never
    runs. In a harness venv that per-test wiring errored every static
    test: the 2026-12-30 verifier runs measured 107, then 108 and
    then 108 errors, 0 failures, one per test outside test_init.py —
    the second with every function-scoped fixture the plugin defines
    already cut off at the body from a tryfirst pytest_fixture_setup
    hook, which is why cutting bodies is not enough: the request
    itself pulls in the rest; the third with the plugin module's
    function-scoped autouse fixtures already pruned out of the
    closures, which is why the module- and session-scoped ones have
    to go too. tests/conftest.py must prune every autouse fixture the
    plugin package defines, at any scope, out of each static item's
    fixture closure (names_closure), discriminating on the fixture's
    owning module rather than a list of names, with test_init.py —
    the one module that runs inside Home Assistant — as the only
    exception."""
    conftest_src = (ROOT / "tests" / "conftest.py").read_text(
        encoding="utf-8")
    tree = ast.parse(conftest_src)

    # The guard: `if _phcc is not None:` — the block only exists in a
    # venv that imported the harness plugin.
    guarded = [node for node in ast.walk(tree)
               if isinstance(node, ast.If)
               and isinstance(node.test, ast.Compare)
               and isinstance(node.test.left, ast.Name)
               and node.test.left.id == "_phcc"]
    assert guarded, (
        "tests/conftest.py must prune the plugin's fixtures only when "
        "the harness plugin was imported (if _phcc is not None:)")

    # The pruning runs from a collection hook: a fixture an item
    # never names is a fixture never set up, never torn down, and
    # never wrapped in the event-loop machinery the request drags in.
    hooks = [sub for node in guarded
             for sub in ast.walk(node)
             if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef))
             and sub.name == "pytest_collection_modifyitems"]
    assert hooks, (
        "tests/conftest.py must drop the plugin's per-test fixtures "
        "from a pytest_collection_modifyitems hook")
    src = "\n".join(ast.unparse(node) for node in guarded)

    # names_closure is the very list item.fixturenames aliases, and
    # slice-assigning it is how pytest's own prune_dependency_tree
    # reduces a closure — the pruned names are never requested.
    assert "names_closure" in src, (
        "the fix must prune the item's fixture closure "
        "(names_closure), not just the fixture bodies")
    # The discriminator is the owning module, not a list of names, so
    # every fixture the plugin defines is covered — including any its
    # next release adds, wherever in the package it lands.
    assert "__module__" in src and "_phcc.__name__" in src, (
        "the fix must discriminate on the fixture's owning module "
        "(fixturedef.func.__module__ vs _phcc.__name__)")
    # The package, not the one module these fixtures happen to live in
    # today: a fixture a later release moves to another module of the
    # package is the plugin's fixture all the same. The package name
    # must come from the imported plugin module, not from a hardcoded
    # string a rename or a vendored copy leaves behind.
    assert "startswith(_PHCC_PACKAGE" in src, (
        "the fix must match the package prefix in the predicate, not "
        "just name the package: matching only the module the fixtures "
        "live in today is the narrower rule")
    assert "pytest_homeassistant_custom_component" not in src, (
        "the fix must derive the package name from the imported "
        "plugin module instead of hardcoding it")
    # Every scope, with no scope filter in the predicate at all: the
    # third failed revision pruned only the plugin module's
    # function-scoped autouse fixtures and measured 108 errors again,
    # because the module- and session-scoped ones run the same
    # plumbing around a static module and session. A higher-scoped
    # fixture is set up on the first request that keeps it, and the
    # only items that keep the plugin's are test_init.py's, so
    # pruning them from a static item takes nothing away from them.
    scope_reads = [probe for probe in (".scope", '"scope"', "'scope'")
                   if probe in src]
    assert not scope_reads, (
        "the fix must prune the plugin's autouse fixtures at every "
        "scope: fixturedef.scope == ... and getattr(fixturedef, "
        "'scope') are the same function-only filter, written twice")
    # Only the autouse ones, and never a name the item asked for: a
    # fixture in the test's own signature or in an indirect parametrize
    # is the test's choice, and pruning it leaves the argument in the
    # signature, where pytest dies with a KeyError filling it.
    assert "_autouse" in src, (
        "the fix must prune only the plugin's autouse fixtures, not "
        "the plain ones a static test requests by name")
    assert "argnames" in src, (
        "the fix must leave the names a static test asked for in its "
        "closure: autouse-ness alone cannot tell an asked-for fixture "
        "from one the plugin forced into the closure")
    # The one exception, and the two mechanisms that measured still
    # failing in the harness venv must not come back: redefining the
    # plugin's autouse names as no-op fixtures (five names cannot
    # cover a plugin that grows), and cutting the bodies from a
    # pytest_fixture_setup hook (the request itself pulls in the
    # rest of the per-test wiring).
    assert "test_init.py" in src, (
        "the fix must hand test_init.py the plugin's real bodies")
    assert "@pytest.fixture" not in conftest_src, (
        "the fix must not redefine the plugin's autouse fixture names "
        "as no-ops: an earlier revision did, and the verifier run "
        "measured it still failing")
    assert "def pytest_fixture_setup" not in conftest_src, (
        "cutting the fixture bodies from a pytest_fixture_setup hook "
        "is the mechanism an earlier revision tried, and the verifier "
        "run measured it still failing")
