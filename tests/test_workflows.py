"""The CI itself: .github/workflows/validate.yml and tests.yml.

GitHub Actions does not run here, so these checks are the only guard
the pipelines have: both files must parse as YAML and carry the
pieces the pipelines are made of — HACS validation and hassfest on
every push and pull request plus nightly (the catalog and the actions
move under commits that did not touch this repo), the suite on
Python 3.14 with the harness pinned in requirements_test.txt, and the
root pytest.ini that puts the harness's async fixtures in
pytest-asyncio's auto mode.

One YAML gotcha matters to every check here: YAML 1.1 reads the bare
`on:` key as the boolean True, while GitHub reads it as the string.
triggers() accepts either spelling.
"""

import configparser
import pathlib

import yaml

ROOT = pathlib.Path(__file__).parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"

# The one pin requirements_test.txt carries; the harness pins the Home
# Assistant release CI runs the suite against.
HARNESS_PIN = "pytest-homeassistant-custom-component==0.13.375"


def load(name):
    path = WORKFLOWS / name
    assert path.is_file(), f"{path.relative_to(ROOT)} is missing"
    with open(path, encoding="utf-8") as fh:
        workflow = yaml.safe_load(fh)
    assert isinstance(workflow, dict), f"{name} is not a YAML mapping"
    return workflow


def triggers(workflow):
    """The `on:` section, under either YAML spelling of the key."""
    for key in ("on", True):
        if key in workflow:
            return workflow[key]
    raise AssertionError("the workflow has no `on:` section")


def steps(workflow, job_name):
    jobs = workflow["jobs"]
    assert job_name in jobs, f"no {job_name} job: {sorted(jobs)}"
    return jobs[job_name]["steps"]


def run_lines(workflow):
    return [str(step.get("run", ""))
            for job in workflow["jobs"].values()
            for step in job["steps"]]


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
