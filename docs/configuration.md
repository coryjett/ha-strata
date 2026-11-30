# Configuration

Add the integration from **Settings → Devices & services → Add integration → Strata**.

| Field | Default | Description |
|---|---|---|
| Strata URL | `http://localhost:8080` | The server root. Checked with `GET /health` before the entry is created. |
| API key | (empty) | Only if your Strata was started with one. It is sent on every request, including `/health` and `/metrics`. A 401 or 403 is reported as an authentication error. |

The key is sent only in the `Authorization` header, never in a URL, error message or log line.

## Options

Open the integration's **⋮ → Configure** menu.

| Option | Default | Description |
|---|---|---|
| Polling interval | 15 s | How often `/health` and `/metrics` are read. |
| Assist endpoint | `strata` | Where the conversation agent sends chat: this server's own `/v1`, or `custom`. |
| Custom endpoint | (none) | Base URL and optional key of any OpenAI-compatible endpoint, for example a gateway in front of the same server. Checked with `/v1/models`. |
| Model | first listed | Chosen from the endpoint's `/v1/models`. |
| Extra system prompt | (empty) | Sent as a `system` message. |
| Home Assistant tools | `assist` | `assist` lets the model control your devices through Home Assistant's LLM API (up to 10 tool rounds per turn); `none` is plain chat. |
| Max tokens / temperature | 512 / 0.7 | Generation settings. |

## Using the Assist agent

The integration never replaces Home Assistant's default agent. To use it, open
**Settings → Voice assistants**, pick or create an assistant, and choose the
`conversation.strata…` entity as its conversation agent.
