from types import SimpleNamespace

import keyring
import pytest
from keyring.errors import KeyringError
from rich.console import Console

from lucy import tracing, user_config
from lucy.config import APP_NAME, TRACING_PROVIDER
from lucy.ui import tracing as ui_tracing
from lucy.user_config import DEFAULT_TRACING_PROJECT, TracingSettings, UserConfig, load_user_config, save_user_config

KEY_SLOT = (APP_NAME, TRACING_PROVIDER)
EU = "https://eu.api.smith.langchain.com"


@pytest.fixture
def flow(monkeypatch):
    """TracingUI on a recording console with scripted prompts and LangSmith verdicts.

    `keys` feeds getpass, `verdicts` feeds key validation (True, False or an
    exception to raise), `confirm` answers "Do you already have a key?".
    Running out of either list means the flow asked for something it shouldn't.
    """
    console = Console(record=True, width=200, force_terminal=False)
    state = SimpleNamespace(keys=[], verdicts=[], checked=[], confirm=True)

    def fake_getpass(prompt):
        assert state.keys, "unexpected key prompt"
        return state.keys.pop(0)

    def fake_validate(config):
        assert state.verdicts, "unexpected key validation"
        state.checked.append((config.api_key, config.endpoint, config.project))
        verdict = state.verdicts.pop(0)
        if isinstance(verdict, BaseException):
            raise verdict
        return verdict

    monkeypatch.setattr(ui_tracing, "getpass", fake_getpass)
    monkeypatch.setattr(ui_tracing.Confirm, "ask", lambda *a, **k: state.confirm)
    monkeypatch.setattr(tracing, "validate_tracing_config", fake_validate)
    monkeypatch.setattr(tracing, "load_tracing_dependencies", lambda: None)

    state.ui = ui_tracing.TracingUI(console)
    state.run = lambda action="status", **kw: state.ui.render_tracing_flow(action, **kw)
    state.text = lambda: console.export_text(clear=False)
    return state


def enabled():
    return load_user_config().tracing.enabled


def preset(fake_keyring, key="lsv2_old", **settings):
    save_user_config(UserConfig(tracing=TracingSettings(**settings)))
    if key:
        fake_keyring[KEY_SLOT] = key


# ---------- on: no stored key ----------

def test_on_first_time_verifies_stores_and_enables(flow, fake_keyring):
    flow.keys = ["lsv2_good"]
    flow.verdicts = [True]

    flow.run("on")

    assert fake_keyring == {KEY_SLOT: "lsv2_good"}
    assert enabled() is True
    text = flow.text()
    assert "Key verified and saved to your OS keyring" in text
    assert "Tracing is on." in text
    assert ui_tracing.PRIVACY_NOTE in text
    assert "lsv2_good" not in text


def test_on_retries_after_rejected_key(flow, fake_keyring):
    flow.keys = ["lsv2_bad", "lsv2_good"]
    flow.verdicts = [False, True]

    flow.run("on")

    assert fake_keyring == {KEY_SLOT: "lsv2_good"}
    assert enabled() is True
    assert "rejected that key" in flow.text()
    assert f"--endpoint {EU}" in flow.text()


def test_on_empty_input_cancels_without_saving(flow, fake_keyring):
    flow.keys = [""]

    flow.run("on")

    assert fake_keyring == {}
    assert not user_config.CONFIG_FILE.exists()
    assert "Cancelled" in flow.text()


def test_on_without_a_key_explains_where_to_get_one(flow, fake_keyring):
    flow.confirm = False

    flow.run("on")

    assert fake_keyring == {}
    assert not user_config.CONFIG_FILE.exists()
    assert "Create one first" in flow.text()


def test_on_new_key_unverifiable_offline_is_not_saved(flow, fake_keyring):
    flow.keys = ["lsv2_good"]
    flow.verdicts = [ConnectionError("offline")]

    flow.run("on")

    assert fake_keyring == {}
    assert not user_config.CONFIG_FILE.exists()
    assert "It was not saved" in flow.text()


def test_on_unexpected_verification_error_aborts(flow, fake_keyring):
    flow.keys = ["lsv2_good"]
    flow.verdicts = [RuntimeError("HTTP 500")]

    flow.run("on")

    assert fake_keyring == {}
    assert not user_config.CONFIG_FILE.exists()
    assert "unexpected error" in flow.text()


# ---------- on: stored key ----------

def test_on_with_valid_stored_key_does_not_prompt(flow, fake_keyring):
    preset(fake_keyring)
    flow.verdicts = [True]

    flow.run("on")

    assert enabled() is True
    assert fake_keyring == {KEY_SLOT: "lsv2_old"}
    assert flow.checked == [("lsv2_old", "https://api.smith.langchain.com", DEFAULT_TRACING_PROJECT)]


def test_on_with_rejected_stored_key_asks_for_new_one(flow, fake_keyring):
    preset(fake_keyring)
    flow.keys = ["lsv2_new"]
    flow.verdicts = [False, True]

    flow.run("on")

    assert fake_keyring == {KEY_SLOT: "lsv2_new"}
    assert enabled() is True
    assert "rejected your stored key" in flow.text()


def test_on_with_stored_key_offline_enables_with_warning(flow, fake_keyring):
    preset(fake_keyring)
    flow.verdicts = [ConnectionError("offline")]

    flow.run("on")

    assert enabled() is True
    assert "Using it anyway" in flow.text()


def test_on_saves_project_and_endpoint_and_verifies_against_them(flow, fake_keyring):
    preset(fake_keyring)
    flow.verdicts = [True]

    flow.run("on", project="team-project", endpoint=EU + "/")

    settings = load_user_config().tracing
    assert (settings.enabled, settings.project, settings.endpoint) == (True, "team-project", EU)
    assert flow.checked == [("lsv2_old", EU, "team-project")]


def test_on_invalid_endpoint_errors_before_anything_else(flow, fake_keyring):
    flow.run("on", endpoint="eu.api.smith.langchain.com")

    assert "endpoint: must be an http(s) URL" in flow.text()
    assert not user_config.CONFIG_FILE.exists()


def test_on_missing_dependencies_errors_before_prompting(flow, fake_keyring, monkeypatch):
    def missing():
        raise tracing.TracingSetupError(
            "Tracing dependencies are not installed",
            "Install them with: pip install 'lucy-code[tracing]'.",
        )

    monkeypatch.setattr(tracing, "load_tracing_dependencies", missing)

    flow.run("on")

    assert "pip install 'lucy-code[tracing]'." in flow.text()  # brackets survive Rich markup
    assert not user_config.CONFIG_FILE.exists()


def test_on_keyring_unavailable_errors(flow, monkeypatch):
    def broken(*args):
        raise KeyringError("no backend")

    monkeypatch.setattr(keyring, "get_password", broken)

    flow.run("on")

    assert "Cannot access the OS keyring" in flow.text()
    assert not user_config.CONFIG_FILE.exists()


def test_on_with_broken_config_reports_and_leaves_file_alone(flow):
    user_config.CONFIG_FILE.parent.mkdir(parents=True)
    user_config.CONFIG_FILE.write_text("[tracing]\nenabeld = true\n")

    flow.run("on")

    assert "tracing.enabeld" in flow.text()
    assert user_config.CONFIG_FILE.read_text() == "[tracing]\nenabeld = true\n"


def test_on_warns_when_env_override_keeps_it_off(flow, fake_keyring, monkeypatch):
    preset(fake_keyring)
    flow.verdicts = [True]
    monkeypatch.setenv("LUCY_TRACING", "0")

    flow.run("on")

    assert enabled() is True
    assert "LUCY_TRACING is set in this shell and still forces tracing off" in flow.text()


# ---------- off ----------

def test_off_disables_and_keeps_key(flow, fake_keyring):
    preset(fake_keyring, enabled=True)

    flow.run("off")

    assert enabled() is False
    assert fake_keyring == {KEY_SLOT: "lsv2_old"}
    assert "Tracing is off." in flow.text()
    assert "--forget-key" in flow.text()


def test_off_forget_key_removes_key(flow, fake_keyring):
    preset(fake_keyring, enabled=True)

    flow.run("off", forget_key=True)

    assert enabled() is False
    assert fake_keyring == {}
    assert "removed from the OS keyring" in flow.text()


def test_off_when_already_off_writes_nothing(flow, fake_keyring):
    flow.run("off")

    assert not user_config.CONFIG_FILE.exists()
    assert "already off" in flow.text()


# ---------- status ----------

def test_status_shows_settings_without_network(flow, fake_keyring):
    preset(fake_keyring, enabled=True, project="team-project")

    flow.run("status")

    text = flow.text()
    assert "Status:   On" in text
    assert "Project:  team-project" in text
    assert "API key:  Stored in OS keyring" in text
    assert str(user_config.CONFIG_FILE) in text
    assert "lsv2_old" not in text


def test_status_defaults_and_override_note(flow, monkeypatch):
    monkeypatch.setenv("LUCY_TRACING", "1")

    flow.run()

    text = flow.text()
    assert "Status:   On (forced by LUCY_TRACING in this shell)" in text
    assert "API key:  Not stored" in text


# ---------- startup notice ----------

def test_active_notice_shows_project_verbatim(flow):
    config = tracing.TracingConfig(endpoint=EU, project="team[lucy]", api_key="lsv2_x")

    flow.ui.render_active_notice(config)

    assert "Tracing to LangSmith → project team[lucy] (eu.api.smith.langchain.com)" in flow.text()
    assert "lsv2_x" not in flow.text()
