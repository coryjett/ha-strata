"""The strata Assist conversation agent.

One Assist turn, as Home Assistant 2026.11 defines it: the pipeline
hands the entity a ``ChatLog`` — the system prompt, the conversation so
far, and the LLM API whose tools the model may use. This entity sends
that log to an OpenAI-compatible endpoint (this server's own ``/v1`` by
default, or the custom one set in the options) and writes the answer
back into the log, which is what runs the Home Assistant tool calls
(at most MAX_TOOL_ROUNDS rounds) and streams the reply on to the
pipeline.

The names here are the ones Home Assistant actually has. An agent
overrides ``_async_handle_message(user_input, chat_log)`` and returns
``async_get_result_from_chat_log(user_input, chat_log)``; the chat log
comes from Home Assistant, never from the agent. Every name imported
from ``homeassistant.components.conversation`` is checked against that
module's ``__all__`` in test_ha_glue.py, because an ImportError here is
only visible when HA loads the platform. (``probatio`` is Home
Assistant's own voluptuous-to-OpenAPI dependency — its ``llm`` helper
imports it — so the integration still installs no requirements.)

The chat client is synchronous urllib (tools/ha-strata's core), so the
blocking read runs in an executor job and hands parsed SSE events to
the event loop through a queue; that is what keeps the reply streaming.
Glue only: everything that can go wrong with the HTTP is the core's two
error types, mapped onto HomeAssistantError here.
"""

import asyncio
import logging
from typing import Literal, override

import probatio

from homeassistant.components.conversation import (
    AssistantContent,
    AssistantContentDeltaDict,
    ChatLog,
    ConversationEntity,
    ConversationEntityFeature,
    ConversationInput,
    ConversationResult,
    ConverseError,
    SystemContent,
    ToolResultContent,
    UserContent,
    async_get_result_from_chat_log,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import llm
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.json import json_dumps
from homeassistant.util.ulid import ulid_now

from .const import (
    CONF_API_KEY,
    CONF_ASSIST_ENDPOINT,
    CONF_CUSTOM_API_KEY,
    CONF_CUSTOM_BASE_URL,
    CONF_LLM_API,
    CONF_MAX_TOKENS,
    CONF_MODEL,
    CONF_PROMPT,
    CONF_TEMPERATURE,
    CONF_URL,
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    DOMAIN,
    ENDPOINT_CUSTOM,
    LLM_API_ASSIST,
    LLM_API_NONE,
    MAX_TOOL_ROUNDS,
)
from .strata_client import (
    AuthError,
    ConnectError,
    UrllibSession,
    build_request,
    parse_stream,
    post_chat,
)

_LOGGER = logging.getLogger(__name__)

# Chat rounds are long (a tool-calling model can think for minutes);
# the sensor polls keep their own short timeout.
CHAT_TIMEOUT = 120.0


def _format_tool(tool, custom_serializer):
    """One Home Assistant tool as an OpenAI function spec — the shape
    core's own OpenAI-ish integrations send."""
    tool_spec = {
        "name": tool.name,
        "parameters": probatio.to_openapi(
            tool.parameters,
            custom_serializer=custom_serializer,
            openapi_version="3.1.0",
        ),
    }
    if tool.description:
        tool_spec["description"] = tool.description
    return {"type": "function", "function": tool_spec}


def _tool_args(call):
    """A tool call's arguments as the dict Home Assistant wants.

    A small model can emit anything: arguments that are not a JSON
    object become empty, and the tool's own schema validation reports
    what is missing back to the model instead of this turn dying here.
    """
    if isinstance(call.arguments, dict):
        return call.arguments
    if call.raw_arguments is not None:
        _LOGGER.debug("Strata Assist: tool %s sent invalid arguments: %s",
                      call.name, call.raw_arguments)
    return {}


def _messages(chat_log):
    """The chat log's content as OpenAI messages.

    Read once per round, which is how the tool results Home Assistant
    appended while running the last round get back to the model.
    """
    messages = []
    for content in chat_log.content:
        if isinstance(content, SystemContent):
            if content.content:
                messages.append({"role": "system",
                                 "content": content.content})
        elif isinstance(content, UserContent):
            messages.append({"role": "user", "content": content.content})
        elif isinstance(content, AssistantContent):
            message = {"role": "assistant", "content": content.content or ""}
            if content.tool_calls:
                message["tool_calls"] = [
                    {"id": call.id, "type": "function",
                     "function": {"name": call.tool_name,
                                  "arguments": json_dumps(call.tool_args)}}
                    for call in content.tool_calls
                ]
            messages.append(message)
        elif isinstance(content, ToolResultContent):
            messages.append({
                "role": "tool",
                "tool_call_id": content.tool_call_id,
                "name": content.tool_name,
                "content": json_dumps({"data": content.result.data,
                                       "error": content.result.error}),
            })
    return messages


def chat_settings(hass: HomeAssistant, entry: ConfigEntry) -> dict:
    """Resolve one entry's data + options into a chat settings dict.

    ``llm_api`` is the Home Assistant LLM API to offer the model —
    ``assist``, or None when the options say the model gets no tools.
    The model is the explicit option; with none set it falls back to
    what this entry's coordinator last read from ``/health``, so an
    entry created before the option existed (or one set up while
    Strata had no model loaded) still answers without a visit to
    Configure — issue #12. The AI Task platform (ai_task.py) calls
    this too, which is what keeps both platforms on the same endpoint,
    key, model and max tokens. An options change reloads the entry, so
    reading it here is enough.
    """
    data, options = entry.data, entry.options
    if options.get(CONF_ASSIST_ENDPOINT) == ENDPOINT_CUSTOM:
        base = options.get(CONF_CUSTOM_BASE_URL) or data[CONF_URL]
        key = options.get(CONF_CUSTOM_API_KEY) or None
    else:
        base = data[CONF_URL]
        key = data.get(CONF_API_KEY) or None
    llm_api = options.get(CONF_LLM_API, LLM_API_ASSIST)
    model = options.get(CONF_MODEL)
    if not model:
        coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
        if coordinator is not None and coordinator.data:
            model = coordinator.data.get("model")
    return {
        "base": base,
        "key": key,
        "model": model,
        "prompt": options.get(CONF_PROMPT) or "",
        "llm_api": None if llm_api == LLM_API_NONE else LLM_API_ASSIST,
        "max_tokens": options.get(CONF_MAX_TOKENS, DEFAULT_MAX_TOKENS),
        "temperature": options.get(CONF_TEMPERATURE, DEFAULT_TEMPERATURE),
    }


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities,
) -> None:
    """One conversation entity per configured Strata server."""
    async_add_entities([StrataConversationEntity(entry)])


class StrataConversationEntity(ConversationEntity):
    """Assist agent talking to Strata (or any OpenAI-compatible endpoint)."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_supports_streaming = True

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = entry.entry_id
        # The device the sensor platforms already describe: one Strata
        # server, one device, and its Assist agent on that device.
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Strata",
            manufacturer="Strata",
        )
        self.session = UrllibSession(timeout=CHAT_TIMEOUT)
        # The executor jobs reading a stream, kept referenced while they
        # run so the loop cannot drop one mid-round.
        self._pumps: set[asyncio.Future] = set()
        # Declared the way core's own agents declare it: this agent runs
        # Home Assistant tools unless the options say it gets no LLM API.
        # An options change reloads the entry, so reading it here is
        # enough.
        if entry.options.get(CONF_LLM_API, LLM_API_ASSIST) != LLM_API_NONE:
            self._attr_supported_features = ConversationEntityFeature.CONTROL

    @property
    @override
    def supported_languages(self) -> list[str] | Literal["*"]:
        """Any language: this is a general model, not a language-bound
        intent engine."""
        return MATCH_ALL

    @override
    async def _async_handle_message(
        self,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult:
        """One Assist turn: chat rounds, tool calls through the LLM API.

        ``chat_log`` comes from Home Assistant and already holds the
        user's sentence. ``async_provide_llm_data`` builds the system
        prompt (including our extra prompt) and attaches the LLM API
        whose tools the model is offered; writing the answer back into
        the log is what runs those tools and streams the reply. The log
        is re-read every round, which is how the model sees the tool
        results Home Assistant produced.
        """
        settings = chat_settings(self.hass, self._entry)
        if not settings["model"]:
            # Neither an explicit option nor a model ever seen from
            # /health: there is nothing to send the chat to.
            raise HomeAssistantError(
                "Strata: choose the model in the integration's settings "
                "before using it for Assist")

        try:
            await chat_log.async_provide_llm_data(
                user_input.as_llm_context(DOMAIN),
                settings["llm_api"],
                settings["prompt"] or None,
                user_input.extra_system_prompt,
            )
        except ConverseError as err:
            # The LLM API itself failed (no such API, prompt render
            # error): hand Home Assistant the error result rather than
            # raising, which is how the pipeline reports it.
            return err.as_conversation_result()

        tools = None
        if chat_log.llm_api:
            tools = [_format_tool(tool, chat_log.llm_api.custom_serializer)
                     for tool in chat_log.llm_api.tools]

        for _round in range(MAX_TOOL_ROUNDS):
            request = build_request(
                settings["model"],
                _messages(chat_log),
                tools=tools,
                max_tokens=settings["max_tokens"],
                temperature=settings["temperature"],
                stream=True,
            )
            try:
                # The yields are the chat-log entries this round
                # produced. Consuming them is the point: the tool calls
                # among them are executed as they come out, and their
                # results land in the log for the next round.
                async for _content in chat_log.async_add_delta_content_stream(
                        self.entity_id,
                        self._deltas(request, settings, chat_log)):
                    pass
            except AuthError as err:
                raise HomeAssistantError(
                    f"the endpoint refused the API key: {err}") from err
            except ConnectError as err:
                raise HomeAssistantError(
                    f"the endpoint could not be reached: {err}") from err

            if not chat_log.unresponded_tool_results:
                break

        return async_get_result_from_chat_log(user_input, chat_log)

    async def _deltas(self, request, settings, chat_log):
        """One streamed round, as chat-log deltas.

        The endpoint read is blocking urllib, so it runs in an executor
        job that pushes ``parse_stream`` events onto a queue; this
        generator drains that queue, which is what keeps the reply
        streaming. The first delta opens the assistant message (with
        ``role``) and later ones append to it, so the text and the tool
        calls of one answer land as a single assistant message — the
        shape the next round has to see.
        """
        queue: asyncio.Queue = asyncio.Queue()
        loop = self.hass.loop

        def read():
            try:
                response = post_chat(settings["base"], request, self.session,
                                     settings["key"])
                for event in parse_stream(response.lines()):
                    loop.call_soon_threadsafe(queue.put_nowait, event)
            except (AuthError, ConnectError) as err:
                loop.call_soon_threadsafe(queue.put_nowait, ("error", err))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, ("done", None))

        pump = self.hass.async_add_executor_job(read)
        self._pumps.add(pump)
        pump.add_done_callback(self._pumps.discard)

        new_message = True
        while True:
            kind, payload = await queue.get()
            if kind == "done":
                return
            if kind == "error":
                raise payload

            delta: AssistantContentDeltaDict = {}
            if kind == "text":
                delta["content"] = payload
            else:  # ("tool_calls", [ToolCall, ...]) once the stream ends
                if chat_log.llm_api is None:
                    # The model asked for tools this entity may not run.
                    _LOGGER.warning(
                        "Strata Assist: the model asked for %d tool call(s) "
                        "but the Home Assistant LLM API is not in use; "
                        "ignoring them", len(payload))
                    continue
                tool_inputs = []
                for call in payload:
                    if not call.name:
                        _LOGGER.warning(
                            "Strata Assist: dropping a tool call with no "
                            "name (id %s)", call.id)
                        continue
                    # Keep the endpoint's call id when it sent one; a
                    # minted id works just as well, because the same
                    # ToolInput carries it into the log and back out.
                    tool_inputs.append(llm.ToolInput(
                        tool_name=call.name,
                        tool_args=_tool_args(call),
                        id=call.id or ulid_now()))
                delta["tool_calls"] = tool_inputs

            if new_message:
                delta["role"] = "assistant"
                new_message = False
            yield delta
