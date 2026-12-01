"""Put tests/ on sys.path so ``pytest`` from the repo root finds the
test loader (tests/strata_client.py) and the suite imports it as plain
``strata_client``.

The loader imports custom_components/strata/strata_client.py by path,
so the suite exercises exactly the file Home Assistant runs. Everything
except tests/test_model_default.py imports neither the integration
package nor homeassistant; that one file runs against the HA harness
pinned in requirements_test.txt, which CI installs.
"""

import pathlib
import sys

_TESTS = str(pathlib.Path(__file__).parent / "tests")
if _TESTS not in sys.path:
    sys.path.insert(0, _TESTS)
