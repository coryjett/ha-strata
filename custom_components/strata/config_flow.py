"""Config flow for the strata integration.

The user step asks for the Strata URL (default ``http://localhost:8080``
— nothing lab-specific) and an optional API key, validates with
``get_health``, and stores the model that ``/health`` reports as the
entry's model option, so Assist and AI Tasks work before Configure is
ever opened (issue #12). The options flow sets the polling interval
and the Assist endpoint — ``strata`` (this server's own ``/v1``, the
default) or ``custom`` (any OpenAI-compatible base URL plus optional
key, validated with ``list_models``) — then the model (from that
endpoint's ``/v1/models``), an optional prompt, the Home Assistant
LLM API, max tokens and temperature.

Both API key fields are password selectors, so the key is masked in
the form. The options flow's optional text fields carry their stored
values as suggested values, never as schema defaults: the frontend
submits an emptied optional field as absent, and voluptuous re-applies
a default over an absent field — which would restore exactly the key
or prompt the user just cleared.
"""

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_API_KEY,
    CONF_ASSIST_ENDPOINT,
    CONF_CUSTOM_API_KEY,
    CONF_CUSTOM_BASE_URL,
    CONF_LLM_API,
    CONF_MAX_TOKENS,
    CONF_MODEL,
    CONF_POLL_INTERVAL,
    CONF_PROMPT,
    CONF_TEMPERATURE,
    CONF_URL,
    DEFAULT_MAX_TOKENS,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_TEMPERATURE,
    DEFAULT_URL,
    DOMAIN,
    ENDPOINT_CHOICES,
    ENDPOINT_CUSTOM,
    ENDPOINT_STRATA,
    LLM_API_ASSIST,
    LLM_API_CHOICES,
)
from .strata_client import (
    AuthError,
    ConnectError,
    UrllibSession,
    get_health,
    list_models,
)


class StrataConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up one Strata server."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        """Ask for the URL + optional key; validate with get_health."""
        errors = {}
        if user_input is not None:
            url = user_input[CONF_URL].strip()
            api_key = (user_input.get(CONF_API_KEY) or "").strip() or None
            try:
                # With the key, or a keyed Strata answers this validation
                # 401 and the entry can never be created.
                health = await self.hass.async_add_executor_job(
                    get_health, url, UrllibSession(), api_key)
            except AuthError:
                errors["base"] = "auth_failed"
            except ConnectError:
                errors["base"] = "cannot_connect"
            else:
                # The model /health reports becomes the entry's model
                # option (issue #12): a fresh entry answers Assist and
                # AI Tasks without anyone opening Configure. The other
                # options keep their reader-side defaults.
                options = {}
                if health.get("model"):
                    options[CONF_MODEL] = health["model"]
                return self.async_create_entry(
                    title=str(health.get("model") or url),
                    data={CONF_URL: url, CONF_API_KEY: api_key},
                    options=options,
                )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_URL, default=DEFAULT_URL): str,
                # A password selector: the key is masked in the form.
                vol.Optional(CONF_API_KEY): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            }),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """The options flow (polling interval and Assist endpoint)."""
        return StrataOptionsFlow(config_entry)


class StrataOptionsFlow(OptionsFlow):
    """Polling interval, Assist endpoint, model and generation params.

    Steps: ``init`` (interval + endpoint choice), ``custom`` (only when
    the endpoint is ``custom``: base URL + key, validated with
    list_models), ``model`` (from that endpoint's /v1/models) and
    ``assist`` (prompt, LLM API, max tokens, temperature).
    """

    def __init__(self, config_entry: ConfigEntry) -> None:
        self._entry = config_entry
        options = config_entry.options
        self._endpoint = options.get(CONF_ASSIST_ENDPOINT, ENDPOINT_STRATA)
        self._poll_interval = options.get(CONF_POLL_INTERVAL,
                                          DEFAULT_POLL_INTERVAL)
        self._model = options.get(CONF_MODEL, "")
        self._custom_base_url = options.get(CONF_CUSTOM_BASE_URL, "")
        self._custom_api_key = options.get(CONF_CUSTOM_API_KEY)
        self._models = []

    def _endpoint_base_and_key(self):
        """The base URL and key of the endpoint the flow has chosen."""
        if self._endpoint == ENDPOINT_CUSTOM:
            return self._custom_base_url, self._custom_api_key
        return self._entry.data[CONF_URL], self._entry.data.get(CONF_API_KEY)

    async def async_step_init(self, user_input=None):
        """Polling interval and the Assist endpoint choice."""
        if user_input is not None:
            self._endpoint = user_input[CONF_ASSIST_ENDPOINT]
            self._poll_interval = user_input[CONF_POLL_INTERVAL]
            if self._endpoint == ENDPOINT_CUSTOM:
                return await self.async_step_custom()
            return await self.async_step_model()

        options = self._entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(
                    CONF_POLL_INTERVAL,
                    default=options.get(CONF_POLL_INTERVAL,
                                        DEFAULT_POLL_INTERVAL),
                ): vol.All(vol.Coerce(int), vol.Range(min=5, max=3600)),
                vol.Required(
                    CONF_ASSIST_ENDPOINT,
                    default=options.get(CONF_ASSIST_ENDPOINT,
                                        ENDPOINT_STRATA),
                ): vol.In(ENDPOINT_CHOICES),
            }),
        )

    async def async_step_custom(self, user_input=None):
        """A custom OpenAI-compatible endpoint, validated with
        list_models — the same check the model step needs to pass."""
        errors = {}
        if user_input is not None:
            base = user_input[CONF_CUSTOM_BASE_URL].strip()
            key = (user_input.get(CONF_CUSTOM_API_KEY) or "").strip() or None
            try:
                self._models = await self.hass.async_add_executor_job(
                    list_models, base, UrllibSession(), key)
            except AuthError:
                errors["base"] = "auth_failed"
            except ConnectError:
                errors["base"] = "cannot_connect"
            else:
                if not self._models:
                    errors["base"] = "no_models"
                else:
                    self._custom_base_url, self._custom_api_key = base, key
                    return await self.async_step_model()

        return self.async_show_form(
            step_id="custom",
            # suggested_value, not default: an emptied field arrives
            # absent, and a default would be re-applied over that —
            # restoring the key the user just cleared and sending it
            # to the base URL they just changed.
            data_schema=vol.Schema({
                vol.Required(
                    CONF_CUSTOM_BASE_URL,
                    description={
                        "suggested_value": self._custom_base_url},
                ): str,
                vol.Optional(
                    CONF_CUSTOM_API_KEY,
                    description={
                        "suggested_value": self._custom_api_key or ""},
                ): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            }),
            errors=errors,
            # hassfest keeps URLs out of the translation files, so the
            # example base URL in the custom step's description comes
            # from here as a placeholder instead.
            description_placeholders={
                "example_url": "https://llm.example.net/v1",
            },
        )

    async def async_step_model(self, user_input=None):
        """The model, offered from the chosen endpoint's /v1/models."""
        errors = {}
        if not self._models:
            base, key = self._endpoint_base_and_key()
            try:
                self._models = await self.hass.async_add_executor_job(
                    list_models, base, UrllibSession(), key)
            except AuthError:
                errors["base"] = "auth_failed"
            except ConnectError:
                errors["base"] = "cannot_connect"

        if user_input is not None:
            # With a model list the choice came from it; with an empty
            # one the field is a plain str and whatever was typed is
            # accepted as-is.
            if not self._models or user_input[CONF_MODEL] in self._models:
                self._model = user_input[CONF_MODEL]
                return await self.async_step_assist()
            errors["base"] = "no_models"

        options = self._entry.options
        return self.async_show_form(
            step_id="model",
            data_schema=vol.Schema({
                vol.Required(
                    CONF_MODEL,
                    default=options.get(CONF_MODEL)
                    or (self._models[0] if self._models else ""),
                ): vol.In(self._models) if self._models else str,
            }),
            errors=errors,
        )

    async def async_step_assist(self, user_input=None):
        """Prompt, HA LLM API, max tokens and temperature; then save."""
        if user_input is None:
            options = self._entry.options
            return self.async_show_form(
                step_id="assist",
                data_schema=vol.Schema({
                    # suggested_value, not default: see the custom
                    # step — an emptied prompt must clear, not
                    # restore the stored one.
                    vol.Optional(
                        CONF_PROMPT,
                        description={
                            "suggested_value": options.get(CONF_PROMPT,
                                                           "")},
                    ): str,
                    vol.Required(
                        CONF_LLM_API,
                        default=options.get(CONF_LLM_API, LLM_API_ASSIST),
                    ): vol.In(LLM_API_CHOICES),
                    vol.Required(
                        CONF_MAX_TOKENS,
                        default=options.get(CONF_MAX_TOKENS,
                                            DEFAULT_MAX_TOKENS),
                    ): vol.All(vol.Coerce(int), vol.Range(min=1)),
                    vol.Required(
                        CONF_TEMPERATURE,
                        default=options.get(CONF_TEMPERATURE,
                                            DEFAULT_TEMPERATURE),
                    ): vol.All(vol.Coerce(float),
                               vol.Range(min=0, max=2)),
                }),
            )

        new_options = dict(self._entry.options)
        new_options[CONF_POLL_INTERVAL] = self._poll_interval
        new_options[CONF_ASSIST_ENDPOINT] = self._endpoint
        if self._endpoint == ENDPOINT_CUSTOM:
            new_options[CONF_CUSTOM_BASE_URL] = self._custom_base_url
            if self._custom_api_key:
                new_options[CONF_CUSTOM_API_KEY] = self._custom_api_key
            else:
                # The custom step cleared the key (its form left the
                # field empty): it must not stay in the options, nor
                # ride on to the base URL saved with it.
                new_options.pop(CONF_CUSTOM_API_KEY, None)
        else:
            new_options.pop(CONF_CUSTOM_BASE_URL, None)
            new_options.pop(CONF_CUSTOM_API_KEY, None)
        new_options[CONF_MODEL] = self._model
        # An emptied prompt arrives absent, like the emptied key: drop
        # the stored one first, or the update below restores it.
        new_options.pop(CONF_PROMPT, None)
        new_options.update(user_input)
        return self.async_create_entry(title="", data=new_options)
