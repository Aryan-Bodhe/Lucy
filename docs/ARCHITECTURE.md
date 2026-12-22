# Lucy architecture

This is a source-based map for contributors. Recheck the linked modules when
changing behavior; limitations below describe the current checkout, not a roadmap.

## Execution flow

1. The installed `lucy` command calls `lucy.main:main`. It sets tool environment
   defaults, parses arguments with argparse, and calls `dispatch_command`.
2. The dispatcher sends `login`, `logout`, `doctor`, `sessions`, and `tracing`
   (with its `on`/`off`/`status` action) to UI flows.
   With no matching command it starts `run_app`. `usage` is advertised as coming
   soon but currently also falls through to the app.
3. `run_app` creates a `SessionManager`, enters `session_scope`, initializes the
   UI, shows the banner, starts tracing if enabled (`_start_tracing`: after the
   banner so its notice or error survives the screen clear, before the first
   agent exists; failures are shown and Lucy continues), and repeatedly calls
   `handle_request`.
4. `handle_request` reads the prompt and saves a user transcript event. If the
   session has no title and the prompt is not blank, it calls `generate_title`
   (a fresh, tool-less agent separate from the cached one; returns None on any
   error) and falls back to the prompt's first line. It then enters a request
   scope and calls `_handle_request`. That helper calls `run_agent`,
   extracts the response, and calculates current/accumulated usage.
5. `run_agent` lazily constructs and reuses a Strands `Agent` with an `OpenAIModel`.
   It obtains credentials from keyring, appends working-directory/date/timezone
   metadata to the prompt, invokes the model synchronously, and returns the
   Strands result with elapsed time.
6. Agent hooks render tool progress. The sensitive-tool intervention requests
   approval through `ui.approvals` before editor, shell, or Python tool calls.
7. The CLI saves the agent response and usage metadata, then renders the answer
   and a usage rule. Exiting session scope closes the store and resets context IDs.

## Components

| Location | Responsibility |
| --- | --- |
| `lucy/config.py` | App/model constants, cost settings, package-relative skill path, platformdirs state paths |
| `lucy/logger.py` | Rotating file logs with session/request IDs from context variables |
| `lucy/user_config.py` | User settings in `CONFIG_FILE` (TOML under `platformdirs.user_config_dir`): pydantic schema that rejects unknown keys, created on first write, written atomically |
| `lucy/tracing.py` | Opt-in tracing: routes Strands' OpenTelemetry spans (agent cycles, model and tool calls, title agent) to LangSmith's OTLP endpoint. `SessionMetadataProcessor` tags spans so each Lucy session is one LangSmith thread (see below). `resolve_tracing_config` combines config file, keyring key, and `LUCY_TRACING` override; it is the single reader for startup and `lucy doctor`'s `check_tracing`, which never reports `failed` because Lucy works without tracing |
| `lucy/ui/tracing.py` | `lucy tracing on|off|status`: prompts for a LangSmith key, verifies it, stores it in keyring, then updates the config; also the traced-session notice |
| `lucy/cli/` | Routing, interactive orchestration, usage calculations, credential helpers, diagnostic checks |
| `lucy/agent/` | Model/agent construction, tools, lifecycle hooks, interventions, tool parameter summaries |
| `lucy/agent/prompts/system_prompt.py` | Python string used as the agent system prompt |
| `lucy/agent/skills/` | Packaged skills loaded through Strands `AgentSkills`; currently `system-operations` |
| `lucy/ui/` | Rich renderers and prompt-toolkit input; composed by the module-level `ui` instance |
| `lucy/session/` | Pydantic schemas, file storage, session listing, scopes, context variables |
| `tests/` | pytest tests organized by subsystem, with local fixtures and dummy objects |

The source prompt and skill instructions describe Lucy's runtime behavior. They
are product assets, separate from instructions for agents editing this repository.

## Persistence and authentication

`platformdirs.user_state_dir(APP_NAME, APP_AUTHOR)` supplies the state directory.
Config creates it and its `sessions/` child at import time. History lives in
`history.txt`, and the logger writes `logs/app.log` with timed rotation.

Each `sessions/<uuid>/` contains:

- `metadata.json`: `SessionMetadata` with required `started_at`, optional
  `session_title` (None for untitled and pre-title sessions), optional
  `ended_at`, and `usage`, a dictionary keyed by model ID. Title-generation
  token usage is not recorded.
- `transcript.jsonl`: one serialized `TranscriptEvent` per line with timestamp,
  role (`user` or `agent`), and message. Initialization adds an agent event.

A session that was never answered (its `usage` is empty: Lucy was opened and
closed, or every request failed) is deleted when it closes instead of being
kept, and listing leaves out any such session left behind (by a crash, or saved
before this), so `total_count` counts answered sessions only.

`SessionStore` handles file I/O. `SessionRepository` creates stores and lists
summaries. `SessionManager` owns the active store, scopes IDs with ContextVars,
and delegates reads/writes. Transcripts store user/agent text, not a serialized
Strands conversation or tool history. `SessionUI` lists summaries; it does not
currently implement resuming a model conversation.

`CONFIG_FILE` (`platformdirs.user_config_dir`, e.g. `~/.config/Lucy/config.toml`)
holds non-secret user settings; today only `[tracing]` (`enabled`, `project`,
`endpoint`). It is not created at import, only when a command saves settings.
An invalid file is reported, never overwritten.

The LangSmith key is the keyring entry `(APP_NAME, TRACING_PROVIDER)`. Like
OpenAI login, `lucy tracing on` stores a key only after LangSmith accepts it
(`GET {endpoint}/sessions?limit=1`); a stored key is re-checked on each `on`.

The agent reads the keyring entry for `(APP_NAME, MODEL_PROVIDER)`. The login UI
checks the key prefix, then calls `cli.auth.validate_api_key` and writes the key
only if OpenAI accepts it. `validate_api_key` retrieves the model with the key
(`client.models.retrieve`), which checks the key and the model's availability
without spending tokens; `lucy doctor` uses it for stored keys. These paths
should be tested with mocks.

## Known integration gaps to check when touching these areas

Resolve them only when relevant to the requested change, and update this list
when fixed.

- Python support differs between package metadata (>=3.10), README (3.12+), and
  session imports (`datetime.UTC` needs 3.11+).
- Session listing assumes entries are UUID directories with valid metadata; it
  scans a capped set before sorting, which need not contain the newest sessions.
- `UsageMetrics.cached_output_tokens` actually holds cache *write* (input)
  tokens. Renaming it changes the saved metadata schema.
- `lucy/session/vars.py` annotates the context variables as `ContextVar[str]`,
  but `SessionManager` stores `UUID` objects in them.
- Ctrl+D at the prompt raises `EOFError`, which reaches `main`'s generic handler
  instead of the clean shutdown path used for Ctrl+C.

## Tracing threads

With tracing on, every span started inside `request_scope` gets LangSmith
metadata `thread_id` (the session ID) and `lucy_request_id`; every span in a
session gets `lucy_session_id`. LangSmith's threads view therefore shows one
session as one conversation, one trace per turn, and `lucy_request_id` matches
the `req_id` in the logs. Title generation runs before `request_scope`, so its
trace is searchable by `lucy_session_id` but is not a turn; moving it inside the
scope would add it to the thread. The metadata names `session_id` and
`conversation_id` also group threads in LangSmith, so they are not used for
anything else. The context variables hold `UUID` objects despite their `str`
annotations; the processor converts them because OTel silently drops
non-primitive attribute values.

## Usage accounting

`compute_usage_metrics` returns usage for one turn, taken from
`metrics.latest_agent_invocation`. Strands' `metrics.accumulated_usage` spans
every call on the cached agent and must not be saved: `SessionManager` adds each
turn's usage into the per-model totals in `metadata.json`. OpenAI reports cached
tokens inside `inputTokens`, so cost bills them once at the cache rate.
`context_used_pct` is a percentage (0-100) of `MODEL_CONTEXT_WINDOW`.

## Inspection baseline

On 2026-11-28 the ignored `env/` used Python 3.14.4 with the editable package and
its `dev` extra installed. With `XDG_STATE_HOME` set to a temporary directory, the
full suite (`env/bin/python -m pytest -q`) passed: 229 tests.
