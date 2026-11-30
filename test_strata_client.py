"""Tests for the strata integration's HTTP core (#903).

Plain pytest, no homeassistant package, every HTTP call stubbed — the
session seam of custom_components/strata/strata_client.py (imported
through the repo-root strata_client.py loader, so the tests exercise
exactly the file that ships). The fixtures are the recorded /health
and /metrics answers; fixtures/live/metrics.json is the verbatim
capture they were trimmed from.
"""

import json
import pathlib

import pytest

import strata_client
from strata_client import (
    AuthError,
    ConnectError,
    build_request,
    get_health,
    get_metrics,
    list_models,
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
    # and must not invent zeros: every value None, up False.
    values = summarize({}, {})
    assert set(values) == {
        "up", "model", "engine_version", "state", "busy", "queued",
        "tok_s", "tok_s_mean", "prefill_tok_s_mean", "prompt_tokens",
        "generated", "max_context", "vram_free_mib", "cache_parked",
        "cache_slots", "cache_restores", "drafting",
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


# --- /health and /metrics ----------------------------------------------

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


def test_urllib_session_maps_socket_failure():
    # The DEFAULT session's error mapping, without any network: nothing
    # listens on 127.0.0.1:1, and that must land as ConnectError.
    with pytest.raises(ConnectError):
        strata_client.UrllibSession(timeout=2).get("http://127.0.0.1:1/x")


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
# looks at this file (#903 review). It is a test fixture, and the tests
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
    /metrics, not only on /v1 (#903 review): a keyless read of those two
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
