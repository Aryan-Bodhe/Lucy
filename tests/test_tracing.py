import contextvars
import io
import sys
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import keyring
import pytest

import langsmith.integrations.strands_agents as ls_strands
import opentelemetry.sdk.trace.export as otel_export
import strands.telemetry as strands_telemetry
from keyring.errors import KeyringError
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from lucy import tracing, user_config
from lucy.config import APP_NAME, TRACING_PROVIDER
from lucy.session.vars import request_id_var, session_id_var
from lucy.tracing import (
    REQUEST_KEY,
    SESSION_KEY,
    THREAD_KEY,
    SessionMetadataProcessor,
    TracingConfig,
    TracingSetupError,
    resolve_tracing_config,
    setup_tracing,
    tracing_enabled,
    tracing_override,
    validate_tracing_config,
)
from lucy.user_config import TracingSettings, UserConfig, save_user_config

KEY_SLOT = (APP_NAME, TRACING_PROVIDER)


def configure(enabled=True, key="lsv2_test", **settings):
    """Write the (test-isolated) config file and keyring the way `lucy tracing on` would."""
    save_user_config(UserConfig(tracing=TracingSettings(enabled=enabled, **settings)))
    if key is not None:
        keyring.set_password(*KEY_SLOT, key)


class DummyProvider:
    def __init__(self):
        self.processors = []

    def add_span_processor(self, processor):
        self.processors.append(processor)


@pytest.fixture
def fake_otel(monkeypatch):
    """Replace the global-state-touching pieces; record what setup wires up."""
    provider = DummyProvider()
    calls = {}

    def fake_exporter(**kwargs):
        calls["exporter_kwargs"] = kwargs
        return "exporter"

    monkeypatch.setattr(ls_strands, "create_langsmith_exporter", fake_exporter)
    monkeypatch.setattr(otel_export, "BatchSpanProcessor", lambda exp: ("batch", exp))
    monkeypatch.setattr(
        strands_telemetry, "StrandsTelemetry", lambda: SimpleNamespace(tracer_provider=provider)
    )
    calls["provider"] = provider
    return calls


def _block_tracing_imports(monkeypatch):
    # A None entry in sys.modules makes `import` raise ImportError.
    monkeypatch.setitem(sys.modules, "langsmith.integrations.strands_agents", None)


# --- On/off: config file plus LUCY_TRACING override ----------------------

def test_off_by_default_without_touching_keyring_or_deps(monkeypatch):
    def keyring_tripwire(*args):
        raise AssertionError("keyring read while tracing is off")

    monkeypatch.setattr(keyring, "get_password", keyring_tripwire)
    _block_tracing_imports(monkeypatch)

    assert resolve_tracing_config() is None
    assert setup_tracing() is None


@pytest.mark.parametrize("value", ["1", "true", "TRUE", " yes ", "on"])
def test_override_forces_on(monkeypatch, value):
    monkeypatch.setenv("LUCY_TRACING", value)
    assert tracing_override() is True
    assert tracing_enabled(TracingSettings(enabled=False)) is True


@pytest.mark.parametrize("value", ["0", "false", "no", "off", "maybe"])
def test_override_forces_off(monkeypatch, value):
    monkeypatch.setenv("LUCY_TRACING", value)
    assert tracing_override() is False
    assert tracing_enabled(TracingSettings(enabled=True)) is False


@pytest.mark.parametrize("value", [None, "", "  "])
def test_unset_override_defers_to_config(monkeypatch, value):
    if value is not None:
        monkeypatch.setenv("LUCY_TRACING", value)
    assert tracing_override() is None
    assert tracing_enabled(TracingSettings(enabled=True)) is True
    assert tracing_enabled(TracingSettings(enabled=False)) is False


# --- Resolving config file + keyring (startup and doctor) ----------------

def test_resolve_combines_config_file_and_keyring():
    configure(project="team-project", endpoint="https://eu.api.smith.langchain.com/")

    config = resolve_tracing_config()

    assert config == TracingConfig(
        endpoint="https://eu.api.smith.langchain.com", project="team-project", api_key="lsv2_test"
    )
    assert config.host == "eu.api.smith.langchain.com"
    assert config.headers == {"x-api-key": "lsv2_test", "Langsmith-Project": "team-project"}


def test_langsmith_env_vars_are_ignored(monkeypatch):
    # Credentials exported for other projects must never redirect Lucy's traces.
    configure(project="team-project", key="lsv2_keyring")
    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2_from_env")
    monkeypatch.setenv("LANGSMITH_PROJECT", "other-project")
    monkeypatch.setenv("LANGSMITH_ENDPOINT", "https://elsewhere.example")
    monkeypatch.setenv("LANGSMITH_TRACING", "true")

    config = resolve_tracing_config()

    assert (config.api_key, config.project, config.host) == (
        "lsv2_keyring", "team-project", "api.smith.langchain.com"
    )


def test_langsmith_tracing_env_does_not_turn_lucy_tracing_on(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2_from_env")
    assert resolve_tracing_config() is None


def test_override_on_without_stored_key_explains_fix(monkeypatch):
    monkeypatch.setenv("LUCY_TRACING", "1")

    with pytest.raises(TracingSetupError) as info:
        resolve_tracing_config()

    assert info.value.problem == "Tracing is on but no LangSmith API key is stored"
    assert info.value.fix == "Run 'lucy tracing on' to add one."
    assert str(info.value).endswith("Tracing is off.")


def test_enabled_without_stored_key_raises():
    configure(key=None)
    with pytest.raises(TracingSetupError, match="no LangSmith API key"):
        resolve_tracing_config()


def test_keyring_failure_becomes_setup_error(monkeypatch):
    configure()

    def broken(*args):
        raise KeyringError("no backend")

    monkeypatch.setattr(keyring, "get_password", broken)

    with pytest.raises(TracingSetupError, match="OS keyring"):
        resolve_tracing_config()


def test_invalid_config_file_becomes_setup_error():
    user_config.CONFIG_FILE.parent.mkdir(parents=True)
    user_config.CONFIG_FILE.write_text("[tracing]\nenabeld = true\n")

    with pytest.raises(TracingSetupError) as info:
        resolve_tracing_config()

    assert "tracing.enabeld" in info.value.problem
    assert "Fix or delete it" in info.value.fix


def test_config_repr_hides_key():
    config = TracingConfig(endpoint="https://x", project="p", api_key="sk-secret")
    assert "sk-secret" not in repr(config)


# --- Key storage ------------------------------------------------------------

def test_key_store_get_delete_roundtrip(fake_keyring):
    assert tracing.get_tracing_key() is None
    assert tracing.delete_tracing_key() is False

    tracing.store_tracing_key("lsv2_abc")
    assert fake_keyring == {KEY_SLOT: "lsv2_abc"}
    assert tracing.get_tracing_key() == "lsv2_abc"

    assert tracing.delete_tracing_key() is True
    assert fake_keyring == {}


# --- setup_tracing ----------------------------------------------------------

def test_setup_with_missing_dependencies_raises(monkeypatch):
    configure()
    _block_tracing_imports(monkeypatch)

    with pytest.raises(TracingSetupError, match=r"lucy-code\[tracing\]"):
        setup_tracing()


def test_setup_wires_exporter_and_returns_config(fake_otel):
    configure(project="team-project")

    config = setup_tracing()

    assert config.project == "team-project"
    assert fake_otel["exporter_kwargs"] == {
        "endpoint": "https://api.smith.langchain.com/otel/v1/traces",
        "headers": {"x-api-key": "lsv2_test", "Langsmith-Project": "team-project"},
    }
    metadata, batch = fake_otel["provider"].processors
    assert isinstance(metadata, SessionMetadataProcessor)
    assert batch == ("batch", "exporter")


def test_real_exporter_accepts_lucy_arguments():
    # Guards against LangSmith changing the integration's API; builds the
    # exporter without sending anything.
    exporter = ls_strands.create_langsmith_exporter(
        endpoint="https://example.invalid/otel/v1/traces",
        headers={"x-api-key": "key", "Langsmith-Project": "p"},
    )
    try:
        assert isinstance(exporter, ls_strands.LangSmithSpanExporter)
    finally:
        exporter.shutdown()


# --- Session/thread metadata ---------------------------------------------

@pytest.fixture
def traced():
    """A local (non-global) provider with the metadata processor; returns finished spans."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SessionMetadataProcessor())
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test")

    def run(name):
        with tracer.start_as_current_span(name):
            with tracer.start_as_current_span(name + ".child"):
                pass
        return [s for s in exporter.get_finished_spans() if s.name.startswith(name)]

    return run


@contextmanager
def scoped(var, value):
    token = var.set(value)
    try:
        yield
    finally:
        var.reset(token)


# SessionManager stores uuid4() objects in the context vars, so tests do too:
# OTel drops non-string attribute values without raising.

def test_turn_spans_join_the_session_thread(traced):
    sid, rid = uuid4(), uuid4()
    with scoped(session_id_var, sid), scoped(request_id_var, rid):
        spans = traced("turn")

    assert len(spans) == 2  # metadata is on child spans too, not only the root
    for span in spans:
        assert span.attributes[THREAD_KEY] == str(sid)
        assert span.attributes[REQUEST_KEY] == str(rid)
        assert span.attributes[SESSION_KEY] == str(sid)


def test_work_outside_a_request_stays_out_of_the_thread(traced):
    # Title generation runs in the session but before request_scope opens.
    sid = uuid4()
    with scoped(session_id_var, sid):
        spans = traced("title")

    assert spans
    for span in spans:
        assert span.attributes[SESSION_KEY] == str(sid)
        assert THREAD_KEY not in span.attributes
        assert REQUEST_KEY not in span.attributes


def test_no_session_means_no_metadata(traced):
    spans = traced("bare")
    assert spans
    for span in spans:
        assert not any(key.startswith("langsmith.metadata.") for key in span.attributes)


def test_metadata_reaches_spans_started_in_worker_threads(traced):
    # Strands runs the agent in a thread pool with a copied context.
    sid = uuid4()
    with scoped(session_id_var, sid), scoped(request_id_var, uuid4()):
        ctx = contextvars.copy_context()
        with ThreadPoolExecutor() as pool:
            spans = pool.submit(ctx.run, traced, "worker").result()

    assert len(spans) == 2
    assert {span.attributes[THREAD_KEY] for span in spans} == {str(sid)}


# --- Key validation -------------------------------------------------------

CONFIG = TracingConfig(endpoint="https://ls.example", project="p", api_key="sk-secret")


@pytest.fixture
def urlopen(monkeypatch):
    """Replace the network call; `behaviour` is an exception to raise or None."""
    state = {"behaviour": None, "requests": []}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(request, timeout):
        state["requests"].append((request, timeout))
        if state["behaviour"] is not None:
            raise state["behaviour"]
        return Response()

    monkeypatch.setattr(tracing.urllib.request, "urlopen", fake_urlopen)
    return state


def _http_error(code):
    return urllib.error.HTTPError("https://ls.example/sessions", code, "err", {}, io.BytesIO(b""))


def test_validate_accepts_key(urlopen):
    assert validate_tracing_config(CONFIG) is True

    (request, timeout), = urlopen["requests"]
    assert request.full_url == "https://ls.example/sessions?limit=1"
    assert request.get_header("X-api-key") == "sk-secret"
    assert timeout == tracing.VALIDATION_TIMEOUT_S


@pytest.mark.parametrize("code", [401, 403])
def test_validate_rejected_key_returns_false(urlopen, code):
    urlopen["behaviour"] = _http_error(code)
    assert validate_tracing_config(CONFIG) is False


@pytest.mark.parametrize("error", [urllib.error.URLError("refused"), TimeoutError()])
def test_validate_unreachable_raises_connection_error(urlopen, error):
    urlopen["behaviour"] = error
    with pytest.raises(ConnectionError, match="ls.example"):
        validate_tracing_config(CONFIG)


def test_validate_server_error_propagates(urlopen):
    urlopen["behaviour"] = _http_error(500)
    with pytest.raises(urllib.error.HTTPError):
        validate_tracing_config(CONFIG)
