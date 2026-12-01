"""The testable core of the strata integration, as an importable
module for the pytest suite (CI runs that suite under the HA test
harness, but this loader and the core it loads stay harness-free).

The core itself is custom_components/strata/strata_client.py — that is
the copy that ships when the integration is installed, and the glue
imports it relatively. This module loads that same file **by path**
under its own name, so the tests can ``import strata_client`` without
touching the integration package's ``__init__`` (which imports
homeassistant and is not importable without it). One file, no copy:
whatever the tests exercise is what HA runs. The repo-root conftest.py
puts this directory on sys.path, so ``pytest`` from the repo root finds
everything.
"""

import importlib.util
import pathlib

_CORE_PATH = (pathlib.Path(__file__).parent.parent
              / "custom_components" / "strata" / "strata_client.py")

_spec = importlib.util.spec_from_file_location("strata_client_core",
                                               _CORE_PATH)
_core = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_core)

# The public surface, re-exported by name so `strata_client.X` resolves.
AuthError = _core.AuthError
ConnectError = _core.ConnectError
StrataError = _core.StrataError
AttachmentError = _core.AttachmentError
ReplyError = _core.ReplyError
Response = _core.Response
UrllibSession = _core.UrllibSession
ToolCall = _core.ToolCall
MAX_IMAGE_BYTES = _core.MAX_IMAGE_BYTES
auth_headers = _core.auth_headers
build_image_request = _core.build_image_request
build_request = _core.build_request
get_health = _core.get_health
get_metrics = _core.get_metrics
image_data_url = _core.image_data_url
list_models = _core.list_models
parse_json_reply = _core.parse_json_reply
parse_response = _core.parse_response
parse_stream = _core.parse_stream
post_chat = _core.post_chat
summarize = _core.summarize
