# Configuration

Add the integration from **Settings → Devices & services → Add integration → Strata**.

| Field | Default | Description |
|---|---|---|
| Strata URL | `http://localhost:8080` | The server root. Checked with `GET /health` before the entry is created. |
| API key | (empty) | Only if your Strata was started with one. It is sent on every request, including `/health` and `/metrics`. A 401 or 403 is reported as an authentication error. |

The key is sent only in the `Authorization` header, never in a URL, error message or log line.

Setup stores the model `/health` reports as the entry's model, so the Assist agent and the
AI Task work straight after the integration is added — no need to open **Configure** first.
An entry added while Strata had no model loaded (or one from an older release) falls back
to whatever `/health` reports until you pick a model in **Configure**.

## Options

Open the integration's **⋮ → Configure** menu.

| Option | Default | Description |
|---|---|---|
| Polling interval | 15 s | How often `/health` and `/metrics` are read. |
| Assist endpoint | `strata` | Where the conversation agent sends chat: this server's own `/v1`, or `custom`. |
| Custom endpoint | (none) | Base URL and optional key of any OpenAI-compatible endpoint, for example a gateway in front of the same server. Checked with `/v1/models`. |
| Model | Strata's loaded model | Defaults to the model `/health` reported at setup (or reports now, for an entry set up without one); change it here, chosen from the endpoint's `/v1/models`. |
| Extra system prompt | (empty) | Sent as a `system` message. |
| Home Assistant tools | `assist` | `assist` lets the model control your devices through Home Assistant's LLM API (up to 10 tool rounds per turn); `none` is plain chat. |
| Max tokens / temperature | 512 / 0.7 | Generation settings. |

## Example dashboard

[`examples/dashboard.yaml`](../examples/dashboard.yaml) is a ready-made sections dashboard — the
Status, Throughput and Memory & cache sections of the sample screenshot, built only from core
cards and this integration's entities (the screenshot's Hardware column shows other
integrations' entities).
To use it: **Settings → Dashboards → Add dashboard**, then open the new dashboard's
**⋮ → Raw configuration editor** and paste the file in. Its entity ids assume the default
device name `Strata`; if your entry's device has another name, adjust the `strata_` prefix.

## Using the Assist agent

The integration never replaces Home Assistant's default agent. To use it, open
**Settings → Voice assistants**, pick or create an assistant, and choose the
`conversation.strata…` entity as its conversation agent.

## Describe camera snapshots (AI Task)

The integration also adds one AI Task entity, `ai_task.strata_ai_task`
(shown as **Strata AI Task**). It takes the task's instructions *and* its
image attachments — a camera snapshot, a file — and sends them to the same
endpoint, model, key and max tokens the Assist agent uses. It appears under
**Settings → System → AI → AI Task**, where you can set it as the default
task agent, and you can call it from any automation:

```yaml
action: ai_task.generate_data
data:
  task_name: back door
  instructions: Describe what is happening in one short sentence.
  entity_id: ai_task.strata_ai_task
  attachments:
    media_content_id: media-source://camera/camera.back_door_live_view
    media_content_type: image/jpeg
response_variable: result
```

`result["data"]` is the model's reply. A task that asks for a structure
(a `structure:` of name/value fields) gets the parsed JSON there instead.
Only images are accepted, up to 5 MB each; anything else is rejected with
an error naming the reason.

The model must accept images: Strata's `/metrics` says whether the loaded
model does, in `response.engine.images`. A text-only model answers the
task, but not from the picture.
