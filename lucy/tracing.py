"""Opt-in LangSmith tracing of Strands agent runs.

Settings come from the user config file (``lucy tracing on|off`` writes it)
and the API key from the OS keyring. ``LUCY_TRACING`` may force tracing on or
off for one process. Lucy deliberately reads no ``LANGSMITH_*`` variables and
no ``.env`` file: it runs inside users' projects, and picking up credentials
exported for other work could send sessions to an account nobody chose.

Strands already emits OpenTelemetry spans for every agent cycle, model call
and tool call. This module routes them to LangSmith's OTLP endpoint through
the exporter LangSmith ships for Strands, so a trace shows the whole agent
loop rather than one opaque function call. Traces contain prompts, tool inputs
and tool outputs (including file contents and shell output).
"""
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import urlparse

import keyring
from keyring.errors import KeyringError
from opentelemetry.sdk.trace import SpanProcessor

from lucy.config import APP_NAME, TRACING_PROVIDER
from lucy.logger import get_logger
from lucy.session.vars import request_id_var, session_id_var
from lucy.user_config import ConfigError, TracingSettings, load_user_config

logger = get_logger(__name__)

TRACING_ENV_VAR = "LUCY_TRACING"
_TRUTHY = {"1", "true", "yes", "on"}

# OTel attributes under this prefix become LangSmith run metadata.
_METADATA = "langsmith.metadata."
# LangSmith groups traces into a thread by metadata `thread_id` (also
# `session_id`/`conversation_id`, so those names are avoided for anything else).
THREAD_KEY = _METADATA + "thread_id"
REQUEST_KEY = _METADATA + "lucy_request_id"
SESSION_KEY = _METADATA + "lucy_session_id"


VALIDATION_TIMEOUT_S = 5


class TracingSetupError(RuntimeError):
    """Tracing was requested but cannot be enabled.

    `problem` and `fix` are shown separately by `lucy doctor`; the message
    combines them for the startup error.
    """

    def __init__(self, problem: str, fix: str):
        super().__init__(f"{problem}. {fix} Tracing is off.")
        self.problem = problem
        self.fix = fix


def endpoint_host(endpoint: str) -> str:
    return urlparse(endpoint).netloc or endpoint


@dataclass(frozen=True, slots=True)
class TracingConfig:
    endpoint: str
    project: str
    api_key: str = field(repr=False)  # never in logs, reprs or tracebacks

    @property
    def host(self) -> str:
        return endpoint_host(self.endpoint)

    @property
    def headers(self) -> dict[str, str]:
        return {"x-api-key": self.api_key, "Langsmith-Project": self.project}


class SessionMetadataProcessor(SpanProcessor):
    """Tags every span with the active Lucy session and request IDs.

    A thread turn is whatever runs inside `SessionManager.request_scope()`: one
    user prompt and the agent's answer. Work outside it, such as title
    generation, keeps `lucy_session_id` for search but stays out of the thread.
    LangSmith needs the metadata on every span, not only the root, so it is set
    here rather than through Strands' `trace_attributes` (root span only).
    Strands copies context variables into its worker threads, so the IDs are
    visible to spans started there.
    """

    def on_start(self, span, parent_context=None):
        session_id = session_id_var.get()
        if not session_id:
            return
        # The manager stores UUID objects; OTel silently drops non-primitive
        # attribute values, so convert explicitly.
        session_id = str(session_id)
        span.set_attribute(SESSION_KEY, session_id)
        request_id = request_id_var.get()
        if request_id:
            span.set_attribute(THREAD_KEY, session_id)
            span.set_attribute(REQUEST_KEY, str(request_id))


def tracing_override() -> bool | None:
    """``LUCY_TRACING``, when set, forces tracing on (1/true/yes/on) or off."""
    value = os.environ.get(TRACING_ENV_VAR, "").strip().lower()
    if not value:
        return None
    return value in _TRUTHY


def tracing_enabled(settings: TracingSettings) -> bool:
    override = tracing_override()
    return settings.enabled if override is None else override


def get_tracing_key() -> str | None:
    return keyring.get_password(APP_NAME, TRACING_PROVIDER)


def store_tracing_key(api_key: str) -> None:
    """Store a key the caller has already validated."""
    keyring.set_password(APP_NAME, TRACING_PROVIDER, api_key)
    logger.info("LangSmith API key stored in keyring")


def delete_tracing_key() -> bool:
    """Remove the stored key. Returns False if none was stored."""
    if get_tracing_key() is None:
        return False
    keyring.delete_password(APP_NAME, TRACING_PROVIDER)
    logger.info("LangSmith API key deleted from keyring")
    return True


def resolve_tracing_config() -> TracingConfig | None:
    """Combine config file, keyring and override into a ready-to-use config.

    The single source of truth for startup and `lucy doctor`. Returns None when
    tracing is off; raises TracingSetupError when it is on but cannot work.
    """
    try:
        settings = load_user_config().tracing
    except ConfigError as e:
        raise TracingSetupError(
            f"Config file {e.path} is invalid: {e.reason}",
            "Fix or delete it, then run 'lucy tracing on'.",
        ) from e

    if not tracing_enabled(settings):
        return None

    try:
        api_key = get_tracing_key()
    except KeyringError as e:
        raise TracingSetupError(
            "Cannot read the LangSmith API key from the OS keyring",
            "Check that a keyring service is available and unlocked.",
        ) from e

    if not api_key:
        raise TracingSetupError(
            "Tracing is on but no LangSmith API key is stored",
            "Run 'lucy tracing on' to add one.",
        )

    return TracingConfig(endpoint=settings.endpoint, project=settings.project, api_key=api_key)


def load_tracing_dependencies():
    """Import the optional tracing packages without configuring anything.

    Returns (BatchSpanProcessor, StrandsTelemetry, create_langsmith_exporter).
    Raises TracingSetupError if the `tracing` extra is not installed.
    """
    try:
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from strands.telemetry import StrandsTelemetry
        from langsmith.integrations.strands_agents import create_langsmith_exporter
    except ImportError as e:
        logger.warning("Tracing dependencies missing: %s", e)
        raise TracingSetupError(
            "Tracing dependencies are not installed",
            "Install them with: pip install 'lucy-code[tracing]'.",
        ) from e
    return BatchSpanProcessor, StrandsTelemetry, create_langsmith_exporter


def validate_tracing_config(config: TracingConfig) -> bool:
    """Check that LangSmith accepts the key at the configured endpoint.

    Makes one authenticated read (list at most one project); sends no trace.
    Uses a plain request rather than `langsmith.Client`, whose constructor
    starts extra background requests and logs partially masked keys to stderr
    on failure. Returns True if accepted, False if the key is rejected.
    Raises ConnectionError if LangSmith cannot be reached; other HTTP errors
    propagate.
    """
    request = urllib.request.Request(
        f"{config.endpoint}/sessions?limit=1",
        headers={"x-api-key": config.api_key, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=VALIDATION_TIMEOUT_S):
            pass
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            logger.warning("LangSmith rejected the tracing API key (HTTP %d)", e.code)
            return False
        raise
    except (urllib.error.URLError, TimeoutError) as e:
        raise ConnectionError(f"Cannot reach LangSmith at {config.host}") from e

    logger.info("LangSmith tracing key validated (host=%s)", config.host)
    return True


def setup_tracing() -> TracingConfig | None:
    """Send Strands spans to LangSmith if tracing is on.

    Must run before the first ``Agent`` is created. Returns the active config,
    or None if tracing is off. Raises TracingSetupError if tracing is on but
    cannot be enabled.
    """
    config = resolve_tracing_config()
    if config is None:
        logger.info("LangSmith tracing off")
        return None

    BatchSpanProcessor, StrandsTelemetry, create_langsmith_exporter = load_tracing_dependencies()

    exporter = create_langsmith_exporter(
        endpoint=f"{config.endpoint}/otel/v1/traces",
        headers=config.headers,
    )
    # StrandsTelemetry installs a global tracer provider; the SDK flushes the
    # batch processor at interpreter exit.
    provider = StrandsTelemetry().tracer_provider
    provider.add_span_processor(SessionMetadataProcessor())
    provider.add_span_processor(BatchSpanProcessor(exporter))

    logger.info("LangSmith tracing enabled (project=%s, host=%s)", config.project, config.host)
    return config
