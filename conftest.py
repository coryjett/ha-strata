"""Put tests/ on sys.path so ``pytest`` from the repo root finds the
test loader (tests/strata_client.py) and the suite imports it as plain
``strata_client``.

The loader imports custom_components/strata/strata_client.py by path,
so the suite exercises exactly the file Home Assistant runs. Nothing
here imports the integration package itself: the harness-free tests
reach the core through the loader, and the tests that do import the
package (tests/test_init.py) run under the HA test harness pinned in
requirements_test.txt.
"""

import pathlib
import sys

_TESTS = str(pathlib.Path(__file__).parent / "tests")
if _TESTS not in sys.path:
    sys.path.insert(0, _TESTS)
