"""Constants shared by the strata integration's config flow, coordinator
and platforms (#903)."""

DOMAIN = "strata"

# Config entry data (step user).
CONF_URL = "url"
CONF_API_KEY = "api_key"

# Config entry options.
CONF_POLL_INTERVAL = "poll_interval"
CONF_ASSIST_ENDPOINT = "assist_endpoint"
CONF_CUSTOM_BASE_URL = "custom_base_url"
CONF_CUSTOM_API_KEY = "custom_api_key"
CONF_MODEL = "model"
CONF_PROMPT = "prompt"
CONF_LLM_API = "llm_api"
CONF_MAX_TOKENS = "max_tokens"
CONF_TEMPERATURE = "temperature"

# Where the Assist conversation agent sends its chat requests.
# "strata": the configured server's own /v1. "custom": any
# OpenAI-compatible endpoint (base URL + optional key) — e.g. a
# gateway in front of the same server.
ENDPOINT_STRATA = "strata"
ENDPOINT_CUSTOM = "custom"
ENDPOINT_CHOICES = [ENDPOINT_STRATA, ENDPOINT_CUSTOM]

# Whether the entity runs Home Assistant's LLM API (tool calls).
LLM_API_ASSIST = "assist"
LLM_API_NONE = "none"
LLM_API_CHOICES = [LLM_API_ASSIST, LLM_API_NONE]

# Nothing lab-specific here: the default is whatever host HA itself runs
# on, which is where a self-hosted Strata usually lives.
DEFAULT_URL = "http://localhost:8080"
DEFAULT_POLL_INTERVAL = 15
DEFAULT_MAX_TOKENS = 512
DEFAULT_TEMPERATURE = 0.7

# Chat rounds per conversation turn: a tool-call round trip is one
# round; the loop stops at this many even if the model keeps calling
# tools.
MAX_TOOL_ROUNDS = 10
