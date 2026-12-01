"""Strata's HTTP face, without Home Assistant.

The testable core of the ``strata`` custom integration: ``/health``,
``/metrics`` and the OpenAI-compatible chat endpoint of any
Strata server. No ``homeassistant`` imports anywhere in this file — the
repo's suite stubs every HTTP call and never imports the integration
package, harness or not (CI runs it under the HA test harness), and the
integration ships no third-party requirements.

It lives inside the package because installing a custom integration
copies only ``custom_components/strata/`` into Home Assistant: this is
the one copy that ships. The repo's ``tests/strata_client.py``
loads this file by path, harness-free, so the
glue imports ``from .strata_client import ...`` and the tests import
``strata_client`` — one file, both sides.

The session seam
----------------
Every network function takes a ``session``: an object with

    get(url, headers=None) -> Response
    post_json(url, payload, headers=None, stream=False) -> Response

A ``Response`` has ``.status`` (int), ``.json()`` (parsed body, raising
ValueError on a non-JSON body) and, for a streamed POST, ``.lines()``
(an iterator over the SSE lines). ``UrllibSession`` is the default
implementation — stdlib urllib, which is why there is no
requirements.txt — and the tests pass a stub instead. The HA glue runs
these functions through an executor job.

Errors
------
``ConnectError`` for a network failure, a non-200 answer or a non-JSON
body; ``AuthError`` for 401/403 (a Strata with an API key set);
``AttachmentError`` for an AI Task attachment that is not an image or
is over ``MAX_IMAGE_BYTES``; ``ReplyError`` when a structured AI Task
got a reply that is not JSON. An API key travels only in an
``Authorization`` header: it is never part of a URL and never
interpolated into an exception message, so it cannot leak through
``str(err)`` or ``repr(err)`` into a log line.
"""

import base64
import json
import urllib.error
import urllib.request
from datetime import datetime, timezone

DEFAULT_TIMEOUT = 10.0


class StrataError(Exception):
    """Base for everything this module raises about a Strata server."""


class ConnectError(StrataError):
    """Network failure, non-200 status, or a body that is not JSON."""


class AuthError(StrataError):
    """HTTP 401/403: the server wants an API key this request did not carry."""


class AttachmentError(StrataError):
    """An attachment a chat request cannot carry: not an image, or too big."""


class ReplyError(StrataError):
    """The reply was not the JSON a structured task asked the model for."""


class Response:
    """A finished HTTP answer: status plus body, parsed on demand."""

    def __init__(self, status, body):
        self.status = status
        self._body = body

    def json(self):
        return json.loads(self._body)


class UrllibSession:
    """The default session: stdlib urllib, no dependencies.

    HTTP 4xx/5xx is returned as a Response (the callers decide what a
    401 means); only a failure to complete a request raises, and the
    message names the URL and the socket-level reason — never a header,
    so an API key cannot ride along into a log line.
    """

    def __init__(self, timeout=DEFAULT_TIMEOUT):
        self.timeout = timeout

    def get(self, url, headers=None):
        return self._open(urllib.request.Request(
            url, headers=dict(headers or {}), method="GET"))

    def post_json(self, url, payload, headers=None, stream=False):
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={**dict(headers or {}), "Content-Type": "application/json"},
            method="POST")
        return self._open(req, stream=stream)

    def _open(self, req, stream=False):
        try:
            resp = urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as err:
            body = err.read().decode("utf-8", "replace")
            return Response(err.code, body)
        except (urllib.error.URLError, OSError) as err:
            reason = getattr(err, "reason", err)
            raise ConnectError(f"{req.full_url}: {reason}") from err
        if stream:
            return _StreamResponse(resp)
        with resp:
            return Response(resp.status, resp.read().decode("utf-8", "replace"))


class _StreamResponse:
    """A streaming urllib answer: the connection stays open and
    ``.lines()`` yields decoded SSE lines until the server closes it."""

    def __init__(self, resp):
        self.status = resp.status
        self._resp = resp

    def json(self):
        raise ValueError("a streamed response has no single JSON body")

    def lines(self):
        for raw in self._resp:
            yield raw.decode("utf-8", "replace")


def _join(base_url, path):
    return base_url.rstrip("/") + path


def _check(response, url):
    """Map a Response's status onto this module's two error kinds."""
    if response.status in (401, 403):
        raise AuthError(f"{url}: HTTP {response.status} (an API key is required)")
    if response.status != 200:
        raise ConnectError(f"{url}: HTTP {response.status}")
    return response


def _get_url_json(url, session, headers=None):
    """GET one full URL and parse its JSON body."""
    try:
        response = session.get(url, headers=headers or {})
    except OSError as err:
        # A session-level network failure (urllib's, or a stub's): the
        # message names the URL and the cause — never a header, so it
        # can never carry an API key.
        raise ConnectError(f"{url}: {err}") from err
    response = _check(response, url)
    try:
        return response.json()
    except ValueError as err:
        raise ConnectError(f"{url}: body is not JSON ({err})") from err


def _get_json(base_url, path, session, api_key=None):
    """GET one path under a Strata root and parse its JSON body.

    The optional key rides on these two reads as well: a Strata started
    with an API key answers 401 on ``/health`` and ``/metrics``, not
    only on ``/v1``, so a keyless poll can never tell a keyed server
    from a dead one. It goes into the header only (auth_headers).
    """
    session = session or UrllibSession()
    return _get_url_json(_join(base_url, path), session,
                         headers=auth_headers(api_key))


def get_health(base_url, session=None, api_key=None):
    """GET <base>/health — parsed JSON, or ConnectError / AuthError."""
    return _get_json(base_url, "/health", session, api_key)


def get_metrics(base_url, session=None, api_key=None):
    """GET <base>/metrics — parsed JSON, or ConnectError / AuthError."""
    return _get_json(base_url, "/metrics", session, api_key)


def _gib(byte_count):
    """Bytes as GiB with one decimal; None stays None."""
    return None if byte_count is None else round(byte_count / 2**30, 1)


def _mib_to_gib(mebibytes):
    """MiB as GiB with one decimal; None stays None."""
    return None if mebibytes is None else round(mebibytes / 1024, 1)


def _pct(numerator, denominator):
    """A one-decimal percentage of two values; None when either side is
    missing or the denominator is zero — a Strata that has served
    nothing yet gives unknown, not a ZeroDivisionError and not a zero."""
    if numerator is None or denominator is None or denominator == 0:
        return None
    return round(numerator / denominator * 100, 1)


def _per_request(total, requests):
    """A one-decimal per-request average; None on a missing count or a
    Strata that has served no requests yet."""
    if total is None or requests is None or requests == 0:
        return None
    return round(total / requests, 1)


def _utc_datetime(unix_time):
    """A UNIX timestamp as a timezone-aware UTC datetime.

    ``totals.since`` arrives as a float, but a TIMESTAMP sensor's
    native_value must be a datetime carrying a tzinfo — Home Assistant
    raises ValueError on anything else — so the conversion happens here,
    once, rather than in the entity. A missing or unusable value is
    unknown: None, never zero and never a crash.
    """
    if unix_time is None:
        return None
    try:
        return datetime.fromtimestamp(unix_time, tz=timezone.utc)
    except (OverflowError, OSError, TypeError, ValueError):
        return None


def _pcie_link(bottleneck):
    """'Gen3 x16' from hardware.gpu_pcie_bottleneck; None without it."""
    if not isinstance(bottleneck, dict):
        return None
    gen, width = bottleneck.get("gen"), bottleneck.get("width")
    if gen is None or width is None:
        return None
    return f"Gen{gen} x{width}"


def _gpu_entries(hardware):
    """The per-GPU values keyed by index, from ``hardware.gpus``; None
    when the Strata reports no GPU list at all. ``mem_used`` is GiB like
    every other byte value; the rest ride through as reported. Each
    entry carries its own ``index`` so a per-GPU sensor built from one
    poll can re-find its GPU, by index, in the next poll's dict."""
    gpus = hardware.get("gpus")
    if not isinstance(gpus, list):
        return None
    entries = {}
    for gpu in gpus:
        if not isinstance(gpu, dict) or gpu.get("index") is None:
            continue
        entries[gpu["index"]] = {
            "index": gpu["index"],
            "name": gpu.get("name"),
            "util": gpu.get("util"),
            "mem_used": _gib(gpu.get("mem_used")),
            "temp": gpu.get("temp"),
            "power": gpu.get("power"),
            "power_limit": gpu.get("power_limit"),
        }
    return entries


def summarize(health, metrics):
    """One dict of sensor values from the two bodies.

    Strata versions add and drop fields freely, so every read is a
    ``.get()``: a missing key gives ``None``, never an exception. The
    key set is the integration's stable surface — sensors, the
    attributes hung off them (sensor.py's ATTRIBUTE_KEYS) and the
    per-GPU entity set are all built from it. Byte values come back as
    GiB with one decimal and ratios as one-decimal percentages, and
    ``since`` comes back as a timezone-aware UTC datetime (the raw
    UNIX float would make the TIMESTAMP sensor fail to write its
    state). ``gpus`` is a dict keyed by GPU index (None when the
    Strata names no GPUs), one entry per ``hardware.gpus`` element,
    each entry carrying its own ``index``.
    """
    health = health or {}
    metrics = metrics or {}
    engine = metrics.get("engine") or {}
    live = metrics.get("live") or {}
    cache = metrics.get("conversation_cache") or {}
    totals = metrics.get("totals") or {}
    hardware = metrics.get("hardware") or {}
    requests = metrics.get("requests") or []
    last = requests[0] if requests and isinstance(requests[0], dict) else {}
    state = live.get("state")
    max_context = engine.get("max_context") or health.get("max_context")
    pcie_rx = hardware.get("gpu_pcie_rx_mb")
    pcie_tx = hardware.get("gpu_pcie_tx_mb")
    return {
        "up": health.get("status") == "ok" and health.get("loaded") is True,
        "model": engine.get("model") or health.get("model"),
        "engine_version": engine.get("version"),
        "state": state,
        "busy": None if state is None else state != "idle",
        "queued": live.get("queued"),
        "tok_s": live.get("tok_s"),
        "tok_s_mean": live.get("tok_s_mean"),
        "prefill_tok_s_mean": live.get("prefill_tok_s_mean"),
        "prompt_tokens": live.get("prompt_tokens"),
        "generated": live.get("generated"),
        "max_context": max_context,
        "vram_free_mib": engine.get("vram_free_mib"),
        "cache_parked": cache.get("parked"),
        "cache_slots": cache.get("slots"),
        "cache_restores": cache.get("restores"),
        "drafting": engine.get("drafting"),
        # the in-flight request, as the Monitor page shows it
        "phase": live.get("phase"),
        "elapsed_s": live.get("elapsed_s"),
        "max_tokens": live.get("max_tokens"),
        "reused": live.get("reused"),
        "context_fill_pct": _pct(live.get("prompt_tokens"), max_context),
        # lifetime totals, reset when Strata restarts
        "total_requests": totals.get("requests"),
        "total_prompt_tokens": totals.get("prompt_tokens"),
        "total_output_tokens": totals.get("output_tokens"),
        "total_reused_tokens": totals.get("reused"),
        "reuse_pct": _pct(totals.get("reused"), totals.get("prompt_tokens")),
        "draft_accept_pct": _pct(totals.get("drafts_accepted"),
                                 totals.get("drafts_offered")),
        "avg_prompt_tokens": _per_request(totals.get("prompt_tokens"),
                                          totals.get("requests")),
        "avg_output_tokens": _per_request(totals.get("output_tokens"),
                                          totals.get("requests")),
        "since": _utc_datetime(totals.get("since")),
        # MoE experts resident in VRAM
        "experts_in_vram": engine.get("expert_slots"),
        "experts_total": engine.get("experts"),
        "expert_cache_gib": _mib_to_gib(engine.get("expert_cache_mib")),
        # conversation cache
        "cache_used_gib": _gib(cache.get("bytes")),
        "cache_budget_gib": _mib_to_gib(cache.get("budget_mib")),
        "cache_evictions": cache.get("evictions"),
        "cache_parks": cache.get("parks"),
        "cache_requests_reused_pct": _pct(cache.get("requests_reused"),
                                          cache.get("requests")),
        "cache_last_event": cache.get("last_event"),
        # requests[0] — the newest finished request
        "last_duration_s": last.get("duration_s"),
        "last_first_token_s": last.get("first_engine_token_s"),
        "last_decode_tok_s": last.get("decode_tok_s"),
        "last_hit_rate_pct": _pct(last.get("hit_rate"), 1),
        "last_finish": last.get("finish"),
        # host hardware, as NVML and psutil report it
        "gpu_util_pct": hardware.get("gpu_util"),
        "gpu_mem_used_gib": _gib(hardware.get("gpu_mem_used")),
        "gpu_mem_total_gib": _gib(hardware.get("gpu_mem_total")),
        # hardware.gpu_temp is the hottest card of hardware.gpus
        "gpu_temp_c": hardware.get("gpu_temp"),
        "gpu_power_w": hardware.get("gpu_power"),
        "gpu_power_limit_w": hardware.get("gpu_power_limit"),
        "pcie_mb_s": (None if pcie_rx is None and pcie_tx is None
                      else round((pcie_rx or 0) + (pcie_tx or 0), 1)),
        "pcie_link": _pcie_link(hardware.get("gpu_pcie_bottleneck")),
        "cpu_pct": hardware.get("cpu"),
        "ram_used_gib": _gib(hardware.get("ram_used")),
        "ram_total_gib": _gib(hardware.get("ram_total")),
        "disk_read_mb_s": hardware.get("disk_read_mb"),
        "disk_write_mb_s": hardware.get("disk_write_mb"),
        # one entry per hardware.gpus element, keyed by index
        "gpus": _gpu_entries(hardware),
    }


# --- the OpenAI-compatible chat endpoint -------------------------------
#
# Same design as the gateway client this was modelled on: build the
# request, send it, parse either answer shape.
# The endpoint base may be Strata's own <base>/v1
# or any OpenAI-compatible URL — e.g. a gateway's https front for the
# same server. The key only ever enters an Authorization header.


def auth_headers(api_key):
    """The header set for an optional API key; empty when there is none."""
    if not api_key:
        return {}
    return {"Authorization": f"Bearer {api_key}"}


def _openai_root(base_url):
    """The OpenAI root of an endpoint: the URL with ``/v1`` on it once.

    Accepts a Strata server root (``http://host:8080``) or an endpoint
    URL that already names ``/v1`` (``https://host/v1``) — the two
    shapes the options flow can hold.
    """
    root = base_url.rstrip("/")
    return root if root.endswith("/v1") else root + "/v1"


def list_models(base_url, session=None, api_key=None):
    """GET <base>/v1/models — the model ids the endpoint serves, sorted.

    ``base_url`` may or may not already end in ``/v1``: both the Strata
    server root and an endpoint URL like ``http://host:port/v1`` work.
    """
    session = session or UrllibSession()
    body = _get_url_json(_openai_root(base_url) + "/models", session,
                         headers=auth_headers(api_key))
    return sorted({m["id"] for m in body.get("data", [])
                   if isinstance(m, dict) and "id" in m})


def build_request(model, messages, tools=None, max_tokens=None,
                  temperature=None, stream=True):
    """The /v1/chat/completions payload for one chat round."""
    request = {"model": model, "messages": list(messages), "stream": stream}
    if tools:
        request["tools"] = list(tools)
    if max_tokens is not None:
        request["max_tokens"] = max_tokens
    if temperature is not None:
        request["temperature"] = temperature
    return request


def post_chat(base_url, request, session=None, api_key=None):
    """POST one chat request to <base>/v1/chat/completions; the caller
    parses the Response (``.json()`` or ``.lines()`` via parse_stream)."""
    session = session or UrllibSession()
    url = _openai_root(base_url) + "/chat/completions"
    try:
        response = session.post_json(
            url, request, headers=auth_headers(api_key),
            stream=bool(request.get("stream")))
    except OSError as err:
        raise ConnectError(f"{url}: {err}") from err
    return _check(response, url)


class ToolCall:
    """One tool call from the model. ``arguments`` is the parsed JSON
    object, or None when the model emitted bad JSON — ``raw_arguments``
    then holds the text the model actually sent."""

    def __init__(self, id=None, name=None, arguments=None, raw_arguments=None):
        self.id = id
        self.name = name
        self.arguments = arguments
        self.raw_arguments = raw_arguments

    def __repr__(self):
        return (f"ToolCall(id={self.id!r}, name={self.name!r}, "
                f"arguments={self.arguments!r})")


def _parse_arguments(raw):
    """JSON object from a tool call's argument string; bad JSON gives
    (None, raw) instead of raising — a model can emit anything."""
    if raw is None:
        return None, None
    try:
        return json.loads(raw), None
    except ValueError:
        return None, raw


def parse_response(body):
    """A non-streamed completion → (text, tool_calls).

    ``text`` is the assistant's content or None; ``tool_calls`` is a
    list of ToolCall, empty when the model answered in prose.
    """
    choices = body.get("choices") or []
    message = (choices[0].get("message") or {}) if choices else {}
    text = message.get("content")
    calls = []
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        arguments, raw = _parse_arguments(fn.get("arguments"))
        calls.append(ToolCall(id=call.get("id"), name=fn.get("name"),
                              arguments=arguments, raw_arguments=raw))
    return text, calls


DONE = "[DONE]"


def parse_stream(lines):
    """An SSE chat stream → events, in order.

    Yields ``("text", delta)`` as deltas arrive and, once, at the end,
    ``("tool_calls", [ToolCall, ...])`` when the stream carried tool
    calls. Stops at ``data: [DONE]``. A tool call split across chunks
    (id and name in one, argument fragments in the next) is stitched
    back together by index.
    """
    pending = {}
    order = []
    for line in lines:
        if isinstance(line, bytes):
            line = line.decode("utf-8", "replace")
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == DONE:
            break
        try:
            chunk = json.loads(payload)
        except ValueError:
            continue
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            content = delta.get("content")
            if content:
                yield ("text", content)
            for call in delta.get("tool_calls") or []:
                index = call.get("index", 0)
                slot = pending.setdefault(index, {"id": None, "name": "",
                                                  "arguments": ""})
                if index not in order:
                    order.append(index)
                if call.get("id"):
                    slot["id"] = call["id"]
                fn = call.get("function") or {}
                if fn.get("name"):
                    slot["name"] += fn["name"]
                if fn.get("arguments"):
                    slot["arguments"] += fn["arguments"]
    if order:
        calls = []
        for index in order:
            slot = pending[index]
            arguments, raw = _parse_arguments(slot["arguments"])
            calls.append(ToolCall(id=slot["id"], name=slot["name"] or None,
                                  arguments=arguments, raw_arguments=raw))
        yield ("tool_calls", calls)


# --- one AI Task round: instructions + image attachments ----------------
#
# Strata's /v1/chat/completions takes images as OpenAI content parts: a
# user message whose content is a list of {"type": "text", ...} and
# {"type": "image_url", "image_url": {"url": "data:<mime>;base64,..."}}
# parts (the live /metrics capture reports engine.images: true for a
# model that accepts them). This is what Home Assistant's AI Task
# platform sends to describe, say, a camera snapshot.


MAX_IMAGE_BYTES = 5 * 1024 * 1024


def image_data_url(mime_type, data):
    """One image as an OpenAI image_url data URL.

    A MIME type that is not image/*, or bytes over MAX_IMAGE_BYTES, is
    rejected here — before the payload is ever built — with a message
    naming the reason and (for size) the limit.
    """
    if not mime_type or not mime_type.startswith("image/"):
        raise AttachmentError(
            f"attachment type {mime_type!r} is not an image")
    if len(data) > MAX_IMAGE_BYTES:
        raise AttachmentError(
            f"image attachment is {len(data)} bytes, over the "
            f"{MAX_IMAGE_BYTES // (1024 * 1024)} MB limit")
    return (f"data:{mime_type};base64,"
            + base64.b64encode(data).decode("ascii"))


def build_image_request(model, instructions, images, structure=None,
                        max_tokens=None):
    """The /v1/chat/completions payload for one AI Task.

    One user message: the task's instructions as a text part — with a
    JSON-schema instruction appended when the task asks for a
    structure — and every image as an image_url part. ``images`` is a
    sequence of (mime_type, data) pairs; this core never opens files,
    the Home Assistant glue reads them in an executor job. An AI Task
    is one round with no tools and no streaming, so ``stream`` is off.
    """
    text = instructions
    if structure is not None:
        text = (f"{instructions}\n\n"
                "Respond with a single JSON object matching this JSON "
                "schema, and nothing else:\n"
                + json.dumps(structure))
    content = [{"type": "text", "text": text}]
    for mime_type, data in images:
        content.append({"type": "image_url",
                        "image_url": {"url": image_data_url(mime_type, data)}})
    return build_request(model, [{"role": "user", "content": content}],
                         max_tokens=max_tokens, stream=False)


def parse_json_reply(text):
    """The JSON object a structured task asked for; a reply that is not
    JSON raises ReplyError, which the glue maps onto the Home Assistant
    error for a bad structured response."""
    try:
        return json.loads(text)
    except (TypeError, ValueError) as err:
        raise ReplyError(f"the reply is not JSON: {err}") from err
