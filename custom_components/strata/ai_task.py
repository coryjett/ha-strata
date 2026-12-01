"""The strata AI Task entity: describe a camera snapshot, parse a reply.

One AI Task entity per configured Strata server, named "Strata AI
Task". Home Assistant's ``ai_task.generate_data`` service hands the
entity a ``GenDataTask`` — the task name, the instructions, an optional
structure, and the attachments (Home Assistant has already saved each
one to a file and says what kind it is) — plus a ``ChatLog`` it built
itself. This platform sends the instructions and every image to the
same endpoint, model, key and max tokens the Assist agent uses, and
returns the model's reply as the task result.

The names here are the ones Home Assistant actually has, at the tag
recorded in tests/fixtures/ha/ai_task.json: an entity overrides
``_async_generate_data(task, chat_log)`` and returns a
``GenDataTaskResult``, the way ollama/ai_task.py does. test_ha_glue.py
checks every name this platform imports, overrides, or reads off those
classes against that fixture, because an ImportError or a renamed field
here is only visible when HA loads the platform.

Glue only, like conversation.py: the request-building and reply-parsing
live in strata_client.py (no homeassistant imports there), the blocking
file reads and the endpoint round run in one executor job, and the
core's error types are mapped onto HomeAssistantError here — with the
API key never appearing in any of those messages.
"""

import logging
from typing import override

import probatio

from homeassistant.components.ai_task import (
    AITaskEntity,
    AITaskEntityFeature,
    GenDataTask,
    GenDataTaskResult,
)
from homeassistant.components.conversation import ChatLog
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN
from .conversation import CHAT_TIMEOUT, chat_settings
from .strata_client import (
    AttachmentError,
    AuthError,
    ConnectError,
    ReplyError,
    UrllibSession,
    build_image_request,
    parse_json_reply,
    parse_response,
    post_chat,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities,
) -> None:
    """One AI Task entity per configured Strata server."""
    async_add_entities([StrataAITaskEntity(entry)])


class StrataAITaskEntity(AITaskEntity):
    """Strata as an AI Task: instructions plus image attachments in."""

    _attr_has_entity_name = True
    _attr_translation_key = "strata_ai_task"

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        # Not the conversation entity's unique_id: one device
        # (identifiers {(DOMAIN, entry.entry_id)}) carries both entities,
        # and the friendly name "Strata AI Task" — device name plus the
        # entity name in strings.json — is what the docs and the AI
        # dashboard show.
        self._attr_unique_id = f"{entry.entry_id}-ai-task"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Strata",
            manufacturer="Strata",
        )
        # Same long timeout as the Assist rounds: a vision model
        # describing a snapshot thinks for as long as a chat turn.
        self.session = UrllibSession(timeout=CHAT_TIMEOUT)
        self._attr_supported_features = (
            AITaskEntityFeature.GENERATE_DATA
            | AITaskEntityFeature.SUPPORT_ATTACHMENTS
        )

    def _structure_schema(self, task: GenDataTask, chat_log: ChatLog):
        """The task's structure as a JSON schema dict.

        Home Assistant builds ``task.structure`` with probatio, the same
        schema library its tools use, so it converts exactly the way
        conversation.py's ``_format_tool`` converts a tool's parameters.
        """
        custom_serializer = (chat_log.llm_api.custom_serializer
                             if chat_log.llm_api else None)
        return probatio.to_openapi(task.structure,
                                   custom_serializer=custom_serializer,
                                   openapi_version="3.1.0")

    @override
    async def _async_generate_data(
        self,
        task: GenDataTask,
        chat_log: ChatLog,
    ) -> GenDataTaskResult:
        """One AI Task round: instructions + images, one reply out.

        ``chat_log`` comes from Home Assistant and already holds the
        task's instructions; this platform does not touch its content,
        only its ``conversation_id`` for the result. The attachments
        are files Home Assistant saved (path + MIME on each), so the
        read and the endpoint round happen in one executor job — never
        on the event loop. A structure turns the ask into "answer with
        JSON matching this schema"; the reply is then parsed, and a
        reply that is not JSON raises the same HomeAssistantError the
        reference integrations raise.
        """
        settings = chat_settings(self.hass, self._entry)
        if not settings["model"]:
            # Neither an explicit option nor a model ever seen from
            # /health: there is nothing to send the task to.
            raise HomeAssistantError(
                "Strata: choose the model in the integration's settings "
                "before using it for AI Tasks")

        structure = None
        if task.structure is not None:
            structure = self._structure_schema(task, chat_log)

        def run():
            images = []
            for attachment in task.attachments or []:
                with open(attachment.path, "rb") as handle:
                    images.append((attachment.mime_type, handle.read()))
            request = build_image_request(
                settings["model"], task.instructions, images,
                structure=structure, max_tokens=settings["max_tokens"])
            response = post_chat(settings["base"], request, self.session,
                                 settings["key"])
            return parse_response(response.json())[0]

        try:
            text = await self.hass.async_add_executor_job(run)
        except AuthError as err:
            raise HomeAssistantError(
                f"the endpoint refused the API key: {err}") from err
        except ConnectError as err:
            raise HomeAssistantError(
                f"could not reach Strata: {err}") from err
        except AttachmentError as err:
            # Not an image, or bigger than the cap: say which, plainly.
            raise HomeAssistantError(str(err)) from err
        except OSError as err:
            raise HomeAssistantError(
                f"could not read an attachment: {err}") from err
        except ValueError as err:
            raise HomeAssistantError(
                f"the endpoint returned an unreadable reply: {err}") from err

        if text is None:
            raise HomeAssistantError("the model returned no reply text")

        if task.structure is None:
            return GenDataTaskResult(conversation_id=chat_log.conversation_id,
                                     data=text)
        try:
            data = parse_json_reply(text)
        except ReplyError as err:
            _LOGGER.error("Strata AI Task: failed to parse JSON response: "
                          "%s. Response: %s", err, text)
            raise HomeAssistantError(
                "Error with Strata structured response") from err

        return GenDataTaskResult(conversation_id=chat_log.conversation_id,
                                 data=data)
