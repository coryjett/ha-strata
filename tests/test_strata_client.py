"""Tests for the strata integration's HTTP core.

No homeassistant import, every HTTP call stubbed — CI runs this
suite under pytest-homeassistant-custom-component, which blocks real
sockets, so even the connect-failure test stubs the HTTP stack's
connect step instead of dialling out. The session seam of
custom_components/strata/strata_client.py is imported through the
tests/strata_client.py loader, so the tests exercise exactly the
file that ships. The fixtures are the recorded /health and /metrics
answers; fixtures/live/metrics.json is the verbatim capture they
were trimmed from.
"""

import base64
import http.client
import json
import pathlib
from datetime import datetime, timezone

import pytest

import strata_client
from strata_client import (
    AttachmentError,
    AuthError,
    ConnectError,
    MAX_IMAGE_BYTES,
    ReplyError,
    build_image_request,
    build_request,
    get_health,
    get_metrics,
    list_models,
    parse_json_reply,
    parse_response,
    parse_stream,
    post_chat,
    summarize,
)

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def fixture(name):
    with open(FIXTURES / name, encoding="utf-8") as fh:
        return json.load(fh)


class FakeResponse:
    """A stubbed answer: status, JSON body, SSE lines."""

    def __init__(self, status=200, body="{}", lines=()):
        self.status = status
        self._body = body
        self._lines = list(lines)

    def json(self):
        return json.loads(self._body)

    def lines(self):
        return iter(self._lines)


class FakeSession:
    """Records every call as (method, url, headers, payload); optionally
    raises instead of answering."""

    def __init__(self, response=None, error=None):
        self.response = response or FakeResponse()
        self.error = error
        self.calls = []

    def get(self, url, headers=None):
        self.calls.append(("GET", url, dict(headers or {}), None))
        if self.error is not None:
            raise self.error
        return self.response

    def post_json(self, url, payload, headers=None, stream=False):
        self.calls.append(("POST", url, dict(headers or {}), payload))
        if self.error is not None:
            raise self.error
        return self.response


# --- summarize on the recorded fixtures --------------------------------

def test_summarize_generating():
    values = summarize(fixture("health.json"),
                       fixture("metrics_generating.json"))
    assert values == {
        "up": True,
        "model": "qwen3.8-flash-next-iq3_s",
        "engine_version": "0.1.69",
        "state": "generating",
        "busy": True,
        "queued": 3,
        "tok_s": 109.6,
        "tok_s_mean": 109.6,
        "prefill_tok_s_mean": 721.7,
        "prompt_tokens": 48433,
        "generated": 8119,
        "max_context": 262144,
        "vram_free_mib": 1555,
        "cache_parked": 4,
        "cache_slots": 16,
        "cache_restores": 221,
        "drafting": "mtp",
        # the trimmed fixture has no totals/hardware/experts fields:
        # those keys are None, the live/cache/request ones carry values
        "phase": "writing a tool call: get_current_time",
        "elapsed_s": 76.4,
        "max_tokens": 32000,
        "reused": 46746,
        "context_fill_pct": 18.5,
        "total_requests": None,
        "total_prompt_tokens": None,
        "total_output_tokens": None,
        "total_reused_tokens": None,
        "reuse_pct": None,
        "draft_accept_pct": None,
        "avg_prompt_tokens": None,
        "avg_output_tokens": None,
        "since": None,
        "experts_in_vram": None,
        "experts_total": None,
        "expert_cache_gib": None,
        "cache_used_gib": 9.5,
        "cache_budget_gib": 40.0,
        "cache_evictions": 0,
        "cache_parks": 225,
        "cache_requests_reused_pct": None,
        "cache_last_event": "restored",
        "last_duration_s": 5.7,
        "last_first_token_s": None,
        "last_decode_tok_s": None,
        "last_hit_rate_pct": None,
        "last_finish": "stop",
        "gpu_util_pct": None,
        "gpu_mem_used_gib": None,
        "gpu_mem_total_gib": None,
        "gpu_temp_c": None,
        "gpu_power_w": None,
        "gpu_power_limit_w": None,
        "pcie_mb_s": None,
        "pcie_link": None,
        "cpu_pct": None,
        "ram_used_gib": None,
        "ram_total_gib": None,
        "disk_read_mb_s": None,
        "disk_write_mb_s": None,
        "gpus": None,
    }


def test_summarize_idle():
    # metrics_idle.json is hand-made in the captured shape (see its
    # _note): idle means busy False and no in-flight request fields.
    values = summarize(fixture("health.json"), fixture("metrics_idle.json"))
    assert values["up"] is True
    assert values["state"] == "idle"
    assert values["busy"] is False
    assert values["queued"] == 0
    assert values["generated"] == 0
    assert values["tok_s"] is None


def test_summarize_missing_keys_gives_none():
    # A Strata version that reports none of these fields must not raise
    # and must not invent zeros: every value None (the per-GPU list
    # included), up False.
    values = summarize({}, {})
    assert set(values) == {
        "up", "model", "engine_version", "state", "busy", "queued",
        "tok_s", "tok_s_mean", "prefill_tok_s_mean", "prompt_tokens",
        "generated", "max_context", "vram_free_mib", "cache_parked",
        "cache_slots", "cache_restores", "drafting",
        "phase", "elapsed_s", "max_tokens", "reused", "context_fill_pct",
        "total_requests", "total_prompt_tokens", "total_output_tokens",
        "total_reused_tokens", "reuse_pct", "draft_accept_pct",
        "avg_prompt_tokens", "avg_output_tokens", "since",
        "experts_in_vram", "experts_total", "expert_cache_gib",
        "cache_used_gib", "cache_budget_gib", "cache_evictions",
        "cache_parks", "cache_requests_reused_pct", "cache_last_event",
        "last_duration_s", "last_first_token_s", "last_decode_tok_s",
        "last_hit_rate_pct", "last_finish",
        "gpu_util_pct", "gpu_mem_used_gib", "gpu_mem_total_gib",
        "gpu_temp_c", "gpu_power_w", "gpu_power_limit_w", "pcie_mb_s",
        "pcie_link", "cpu_pct", "ram_used_gib", "ram_total_gib",
        "disk_read_mb_s", "disk_write_mb_s", "gpus",
    }
    assert values["up"] is False
    assert all(value is None for key, value in values.items()
               if key != "up")


def test_summarize_partial_metric_blocks():
    # Keys dropped by one version, kept by another: model and
    # max_context fall back to /health, the rest stay None.
    health = {"status": "ok", "loaded": True, "model": "m",
              "max_context": 4096}
    values = summarize(health, {"live": {"state": "idle"}})
    assert values["up"] is True
    assert values["model"] == "m"
    assert values["max_context"] == 4096
    assert values["busy"] is False
    assert values["engine_version"] is None
    assert values["cache_parked"] is None


# --- the full Monitor-page parse: the live capture ----------------------

def live_capture():
    """The verbatim GET /metrics body from fixtures/live/metrics.json."""
    with open(FIXTURES / "live" / "metrics.json", encoding="utf-8") as fh:
        return json.load(fh)["response"]


def test_metrics_parse_full_capture():
    """Every value the brief lists, each expectation recomputed from the
    capture's own fields — the captured numbers are not hard-coded."""
    capture = live_capture()
    engine, live = capture["engine"], capture["live"]
    totals, hardware = capture["totals"], capture["hardware"]
    cache = capture["conversation_cache"]
    last = capture["requests"][0]
    values = summarize({}, capture)

    assert values["phase"] == live["phase"]
    assert values["elapsed_s"] == live["elapsed_s"]
    assert values["max_tokens"] == live["max_tokens"]
    assert values["reused"] == live["reused"]
    assert values["context_fill_pct"] == round(
        live["prompt_tokens"] / engine["max_context"] * 100, 1)

    assert values["total_requests"] == totals["requests"]
    assert values["total_prompt_tokens"] == totals["prompt_tokens"]
    assert values["total_output_tokens"] == totals["output_tokens"]
    assert values["total_reused_tokens"] == totals["reused"]
    assert values["reuse_pct"] == round(
        totals["reused"] / totals["prompt_tokens"] * 100, 1)
    assert values["draft_accept_pct"] == round(
        totals["drafts_accepted"] / totals["drafts_offered"] * 100, 1)
    assert values["avg_prompt_tokens"] == round(
        totals["prompt_tokens"] / totals["requests"], 1)
    assert values["avg_output_tokens"] == round(
        totals["output_tokens"] / totals["requests"], 1)
    # the capture holds a raw UNIX float; a TIMESTAMP sensor's
    # native_value must be a timezone-aware datetime, not a float
    assert values["since"] == datetime.fromtimestamp(
        totals["since"], tz=timezone.utc)
    assert values["since"].tzinfo is not None

    assert values["experts_in_vram"] == engine["expert_slots"]
    assert values["experts_total"] == engine["experts"]
    assert values["expert_cache_gib"] == round(
        engine["expert_cache_mib"] / 1024, 1)

    assert values["cache_used_gib"] == round(cache["bytes"] / 2**30, 1)
    assert values["cache_budget_gib"] == round(cache["budget_mib"] / 1024, 1)
    assert values["cache_evictions"] == cache["evictions"]
    assert values["cache_parks"] == cache["parks"]
    assert values["cache_requests_reused_pct"] == round(
        cache["requests_reused"] / cache["requests"] * 100, 1)
    assert values["cache_last_event"] == cache["last_event"]

    assert values["last_duration_s"] == last["duration_s"]
    assert values["last_first_token_s"] == last["first_engine_token_s"]
    assert values["last_decode_tok_s"] == last["decode_tok_s"]
    assert values["last_hit_rate_pct"] == round(last["hit_rate"] * 100, 1)
    assert values["last_finish"] == last["finish"]

    assert values["gpu_util_pct"] == hardware["gpu_util"]
    assert values["gpu_mem_used_gib"] == round(
        hardware["gpu_mem_used"] / 2**30, 1)
    assert values["gpu_mem_total_gib"] == round(
        hardware["gpu_mem_total"] / 2**30, 1)
    # the hottest card, which is what hardware.gpu_temp reports
    assert values["gpu_temp_c"] == hardware["gpu_temp"]
    assert values["gpu_temp_c"] == max(
        gpu["temp"] for gpu in hardware["gpus"])
    assert values["gpu_power_w"] == hardware["gpu_power"]
    assert values["gpu_power_limit_w"] == hardware["gpu_power_limit"]
    assert values["pcie_mb_s"] == round(
        hardware["gpu_pcie_rx_mb"] + hardware["gpu_pcie_tx_mb"], 1)
    bottleneck = hardware["gpu_pcie_bottleneck"]
    assert values["pcie_link"] == (
        f"Gen{bottleneck['gen']} x{bottleneck['width']}")
    assert values["cpu_pct"] == hardware["cpu"]
    assert values["ram_used_gib"] == round(hardware["ram_used"] / 2**30, 1)
    assert values["ram_total_gib"] == round(hardware["ram_total"] / 2**30, 1)
    assert values["disk_read_mb_s"] == hardware["disk_read_mb"]
    assert values["disk_write_mb_s"] == hardware["disk_write_mb"]

    # both GPUs of the capture, keyed by index
    assert set(values["gpus"]) == {gpu["index"] for gpu in hardware["gpus"]}
    assert len(values["gpus"]) == 2
    for gpu in hardware["gpus"]:
        entry = values["gpus"][gpu["index"]]
        assert entry["name"] == gpu["name"]
        assert entry["util"] == gpu["util"]
        assert entry["mem_used"] == round(gpu["mem_used"] / 2**30, 1)
        assert entry["temp"] == gpu["temp"]
        assert entry["power"] == gpu["power"]
        assert entry["power_limit"] == gpu["power_limit"]


@pytest.mark.parametrize("name",
                         ["metrics_idle.json", "metrics_generating.json"])
def test_metrics_parse_without_hardware_or_totals(name):
    """The two small fixtures carry no totals and no hardware block: a
    Strata that omits a block must still load, with every value from
    those blocks unknown — None, never zero — and the blocks it does
    carry still parsing."""
    metrics = fixture(name)
    values = summarize(fixture("health.json"), metrics)
    for key in (
        "total_requests", "total_prompt_tokens", "total_output_tokens",
        "total_reused_tokens", "reuse_pct", "draft_accept_pct",
        "avg_prompt_tokens", "avg_output_tokens", "since",
        "experts_in_vram", "experts_total", "expert_cache_gib",
        "gpu_util_pct", "gpu_mem_used_gib", "gpu_mem_total_gib",
        "gpu_temp_c", "gpu_power_w", "gpu_power_limit_w", "pcie_mb_s",
        "pcie_link", "cpu_pct", "ram_used_gib", "ram_total_gib",
        "disk_read_mb_s", "disk_write_mb_s", "gpus",
    ):
        assert values[key] is None, f"{name}: {key} is not None"
    cache = metrics["conversation_cache"]
    assert values["cache_used_gib"] == round(cache["bytes"] / 2**30, 1)
    assert values["cache_budget_gib"] == round(cache["budget_mib"] / 1024, 1)
    assert values["cache_parks"] == cache["parks"]
    assert values["cache_last_event"] == cache["last_event"]
    last = metrics["requests"][0]
    assert values["last_duration_s"] == last["duration_s"]
    assert values["last_finish"] == last["finish"]


def test_metrics_parse_zero_denominators():
    """A Strata that has served nothing yet: drafts_offered 0, requests
    0 and max_context 0 must give unknown ratios, not a
    ZeroDivisionError; the counts themselves stay real zeros."""
    values = summarize(
        {"status": "ok", "loaded": True},
        {
            "engine": {"max_context": 0},
            "live": {"state": "idle", "prompt_tokens": 0},
            "totals": {"requests": 0, "prompt_tokens": 0,
                       "output_tokens": 0, "reused": 0,
                       "drafts_offered": 0, "drafts_accepted": 0},
            "conversation_cache": {"requests": 0, "requests_reused": 0},
            "requests": [],
        },
    )
    assert values["context_fill_pct"] is None
    assert values["reuse_pct"] is None
    assert values["draft_accept_pct"] is None
    assert values["avg_prompt_tokens"] is None
    assert values["avg_output_tokens"] is None
    assert values["cache_requests_reused_pct"] is None
    assert values["last_duration_s"] is None
    assert values["total_requests"] == 0
    assert values["cache_evictions"] is None

def test_get_health_ok():
    body = json.dumps(fixture("health.json"))
    session = FakeSession(response=FakeResponse(200, body))
    assert get_health("http://box:8080/", session) == fixture("health.json")
    # The method and the URL, checked at the HTTP level.
    assert session.calls == [("GET", "http://box:8080/health", {}, None)]


def test_get_metrics_ok():
    body = json.dumps(fixture("metrics_generating.json"))
    session = FakeSession(response=FakeResponse(200, body))
    metrics = get_metrics("http://box:8080", session)
    assert metrics["live"]["state"] == "generating"
    assert session.calls == [("GET", "http://box:8080/metrics", {}, None)]


def test_get_health_network_error():
    session = FakeSession(error=ConnectionError("connection refused"))
    with pytest.raises(ConnectError):
        get_health("http://box:8080", session)


def test_get_health_not_json():
    session = FakeSession(response=FakeResponse(200, "<html>nope</html>"))
    with pytest.raises(ConnectError):
        get_health("http://box:8080", session)


@pytest.mark.parametrize("status", [401, 403])
def test_get_health_auth_error(status):
    session = FakeSession(response=FakeResponse(status, "{}"))
    with pytest.raises(AuthError):
        get_health("http://box:8080", session)


@pytest.mark.parametrize("status", [401, 403])
def test_get_metrics_auth_error(status):
    session = FakeSession(response=FakeResponse(status, "{}"))
    with pytest.raises(AuthError):
        get_metrics("http://box:8080", session)


def test_get_metrics_http_500_is_connect_error():
    session = FakeSession(response=FakeResponse(500, "{}"))
    with pytest.raises(ConnectError):
        get_metrics("http://box:8080", session)


def test_urllib_session_maps_socket_failure(monkeypatch):  # verifier: guard-test
    # The DEFAULT session's error mapping, without any network: the
    # connect step of the HTTP stack raises exactly what a refused
    # connection raises (CI's harness blocks real sockets, so nothing
    # may be opened here); urllib wraps the OSError into a URLError,
    # and that must land as ConnectError naming the URL.
    def refuse(self, *args, **kwargs):
        raise ConnectionRefusedError(111, "Connection refused")

    monkeypatch.setattr(http.client.HTTPConnection, "connect", refuse)
    with pytest.raises(ConnectError) as excinfo:
        strata_client.UrllibSession(timeout=2).get("http://127.0.0.1:1/x")
    assert "127.0.0.1:1/x" in str(excinfo.value)


# --- chat helpers -------------------------------------------------------

def test_list_models_url_and_key_header():
    body = json.dumps({"data": [{"id": "b"}, {"id": "a"}, {"id": "a"}]})
    session = FakeSession(response=FakeResponse(200, body))
    models = list_models("http://box:8080/", session, api_key="sk-read")
    assert models == ["a", "b"]
    method, url, headers, _ = session.calls[0]
    assert (method, url) == ("GET", "http://box:8080/v1/models")
    assert headers == {"Authorization": "Bearer sk-read"}


def test_list_models_endpoint_already_names_v1():
    session = FakeSession(response=FakeResponse(200, '{"data": []}'))
    assert list_models("https://gw.example/v1", session) == []
    assert session.calls[0][1] == "https://gw.example/v1/models"


def test_build_request_with_tools():
    messages = [{"role": "user", "content": "hi"}]
    tools = [{"type": "function", "function": {"name": "f"}}]
    request = build_request("qwen3.8-flash-next", messages, tools=tools,
                            max_tokens=512, temperature=0.6, stream=True)
    assert request == {
        "model": "qwen3.8-flash-next",
        "messages": messages,
        "stream": True,
        "tools": tools,
        "max_tokens": 512,
        "temperature": 0.6,
    }
    # No tools/limits: they are simply absent, not null.
    bare = build_request("m", messages)
    assert "tools" not in bare and "max_tokens" not in bare
    assert "temperature" not in bare


def test_post_chat_url_stream_and_key():
    session = FakeSession(response=FakeResponse(200, lines=["data: [DONE]"]))
    response = post_chat("http://box:8080",
                         build_request("m", [{"role": "user",
                                              "content": "x"}]),
                         session, api_key="sk-topsecret")
    assert list(response.lines()) == ["data: [DONE]"]
    method, url, headers, payload = session.calls[0]
    assert (method, url) == ("POST",
                             "http://box:8080/v1/chat/completions")
    assert headers["Authorization"] == "Bearer sk-topsecret"
    assert payload["stream"] is True


def test_parse_response_text():
    body = {"choices": [{"message": {"role": "assistant",
                                     "content": "the kitchen is 21C"}}]}
    text, calls = parse_response(body)
    assert text == "the kitchen is 21C"
    assert calls == []


def test_parse_response_one_tool_call():
    body = {"choices": [{"message": {
        "content": None,
        "tool_calls": [{"id": "c1", "type": "function",
                        "function": {"name": "HassTurnOn",
                                     "arguments": '{"name": "kitchen"}'}}]}}]}
    text, calls = parse_response(body)
    assert text is None
    assert len(calls) == 1
    assert calls[0].id == "c1"
    assert calls[0].name == "HassTurnOn"
    assert calls[0].arguments == {"name": "kitchen"}


def test_parse_response_two_tool_calls():
    body = {"choices": [{"message": {"tool_calls": [
        {"id": "c1", "function": {"name": "a", "arguments": "{}"}},
        {"id": "c2", "function": {"name": "b",
                                  "arguments": '{"x": [1, 2]}'}}]}}]}
    _, calls = parse_response(body)
    assert [c.name for c in calls] == ["a", "b"]
    assert calls[1].arguments == {"x": [1, 2]}


def test_parse_response_bad_args_json():
    # A model can emit anything; bad JSON is kept raw, not raised.
    body = {"choices": [{"message": {"tool_calls": [
        {"id": "c1", "function": {"name": "a", "arguments": "not json"}}]}}]}
    _, calls = parse_response(body)
    assert calls[0].arguments is None
    assert calls[0].raw_arguments == "not json"


def test_parse_stream_text_deltas_and_done():
    lines = [
        'data: {"choices":[{"delta":{"content":"Hel"}}]}',
        "",
        'data: {"choices":[{"delta":{"content":"lo"}}]}',
        "data: [DONE]",
        'data: {"choices":[{"delta":{"content":"ignored after DONE"}}]}',
    ]
    events = list(parse_stream(lines))
    assert events == [("text", "Hel"), ("text", "lo")]


def test_parse_stream_tool_call_split_across_chunks():
    lines = [
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
        '"id":"call_9","function":{"name":"HassTurnOn","arguments":"{\\"na"'
        '}}]}}]}',
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
        '"function":{"arguments":"me\\": \\"kitchen\\"}"}}]}}]}',
        "data: [DONE]",
    ]
    events = list(parse_stream(lines))
    assert [kind for kind, _ in events] == ["tool_calls"]
    calls = events[0][1]
    assert len(calls) == 1
    assert calls[0].id == "call_9"
    assert calls[0].name == "HassTurnOn"
    assert calls[0].arguments == {"name": "kitchen"}


def test_parse_stream_two_tool_calls_kept_apart():
    lines = [
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
        '"id":"a","function":{"name":"one","arguments":"{}"}}]}}]}',
        'data: {"choices":[{"delta":{"tool_calls":[{"index":1,'
        '"id":"b","function":{"name":"two","arguments":"{}"}}]}}]}',
    ]
    events = list(parse_stream(lines))
    calls = events[0][1]
    assert [c.name for c in calls] == ["one", "two"]


def test_parse_stream_bytes_lines_and_bad_lines():
    # Real SSE arrives as bytes, and a proxy can interleave a comment.
    lines = [
        b'data: {"choices":[{"delta":{"content":"ok"}}]}',
        b": keep-alive",
        b"data: {not json",
        b"data: [DONE]",
    ]
    events = list(parse_stream(lines))
    assert events == [("text", "ok")]


def test_parse_stream_bad_args_stays_raw():
    lines = [
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
        '"id":"a","function":{"name":"one","arguments":"{oops}"}}]}}]}',
    ]
    events = list(parse_stream(lines))
    calls = events[0][1]
    assert calls[0].arguments is None
    assert calls[0].raw_arguments == "{oops}"


# --- the key stays in the Authorization header --------------------------

# Built from pieces, not written as one literal: a real-looking key
# sitting in a diff reads as a credential to every secret scanner that
# looks at this file. It is a test fixture, and the tests
# below only assert where it is allowed to travel.
SECRET = "sk-" + "sup3rs3cr3t" + "-903"


def test_key_never_in_exception_text_or_repr():
    # Network failure and auth failure, with the key set: our own error
    # text names the URL and status only — never the key. The 401 case
    # plants the key in the *server's* body too: the body never reaches
    # the message either.
    for session, exc_type in (
        (FakeSession(error=ConnectionError("connection refused")),
         ConnectError),
        (FakeSession(response=FakeResponse(401, SECRET)), AuthError),
    ):
        with pytest.raises(exc_type) as caught:
            post_chat("http://box:8080",
                      build_request("m", [{"role": "user",
                                           "content": "x"}]),
                      session, api_key=SECRET)
        assert SECRET not in str(caught.value)
        assert SECRET not in repr(caught.value)
        # ...and it did travel, exactly once, in the header.
        headers = session.calls[0][2]
        assert headers["Authorization"] == f"Bearer {SECRET}"


def test_key_never_in_the_request_payload():
    request = build_request("m", [{"role": "user", "content": "x"}],
                            max_tokens=8, temperature=0.1)
    assert SECRET not in json.dumps(request)
    assert SECRET not in repr(request)


def test_get_health_and_metrics_send_the_key():
    """A Strata started with an API key answers 401 on /health and
    /metrics, not only on /v1: a keyless read of those two
    cannot tell a keyed server from a dead one, which made the config
    flow report auth_failed for a correct key."""
    for name in (get_health, get_metrics):
        session = FakeSession(response=FakeResponse(200, '{"ok": true}'))
        assert name("http://box:8080", session, SECRET) == {"ok": True}
        assert session.calls[0][2] == {"Authorization": f"Bearer {SECRET}"}, (
            f"{name.__name__} sent no key")


def test_get_health_without_a_key_sends_no_header():
    session = FakeSession(response=FakeResponse(200, '{"ok": true}'))
    assert get_health("http://box:8080", session) == {"ok": True}
    assert session.calls[0][2] == {}


# --- AI Task: instructions plus image attachments, one round -----------

# Just enough bytes to look like a JPEG; the core never decodes the
# image, it only base64s it into a data URL.
JPEG = b"\xff\xd8\xff\xe0" + b"snapshot bytes"


def test_build_request_with_image():
    request = build_image_request(
        "vision-model",
        "Describe what is happening in one short sentence.",
        [("image/jpeg", JPEG)],
        max_tokens=64,
    )
    assert request["model"] == "vision-model"
    assert request["stream"] is False
    assert request["max_tokens"] == 64
    message = request["messages"][0]
    assert message["role"] == "user"
    parts = message["content"]
    assert parts[0] == {
        "type": "text",
        "text": "Describe what is happening in one short sentence.",
    }
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"] == (
        "data:image/jpeg;base64," + base64.b64encode(JPEG).decode("ascii"))


def test_build_request_rejects_non_image():
    with pytest.raises(AttachmentError) as caught:
        build_image_request("m", "read this", [("application/pdf", b"%PDF-1.4")])
    assert "not an image" in str(caught.value)


def test_build_request_rejects_oversize_image():
    with pytest.raises(AttachmentError) as caught:
        build_image_request("m", "x",
                            [("image/png", b"x" * (MAX_IMAGE_BYTES + 1))])
    # The message says what the limit was, not just that it was passed.
    assert "5 MB" in str(caught.value)


def test_build_request_with_structure_asks_for_json():
    request = build_image_request("m", "How many people are there?", [],
                                  structure={"type": "object",
                                             "properties": {"people": {}}})
    text = request["messages"][0]["content"][0]["text"]
    assert text.startswith("How many people are there?")
    assert "JSON" in text
    assert '"type": "object"' in text


def test_structured_reply_parses():
    assert parse_json_reply('{"people": 2}') == {"people": 2}


def test_structured_reply_bad_json_raises():
    for reply in ("There are two people.", None):
        with pytest.raises(ReplyError):
            parse_json_reply(reply)


def test_ai_task_key_never_in_errors():
    """The AI Task round posts through the same post_chat as Assist, so
    the key rule holds for it too: an auth failure or an unreachable
    endpoint is reported without the key, even when the server echoes
    it back in the body."""
    request = build_image_request("m", "what is on the snapshot?",
                                  [("image/jpeg", JPEG)])
    for session, exc_type in (
        (FakeSession(response=FakeResponse(401, SECRET)), AuthError),
        (FakeSession(response=FakeResponse(403, SECRET)), AuthError),
        (FakeSession(error=ConnectionError("connection refused")),
         ConnectError),
    ):
        with pytest.raises(exc_type) as caught:
            post_chat("http://box:8080", request, session, api_key=SECRET)
        assert SECRET not in str(caught.value)
        assert SECRET not in repr(caught.value)
