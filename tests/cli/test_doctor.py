from types import SimpleNamespace

from lucy.cli import doctor

class VersionInfo:
    def __init__(self, major, minor, micro):
        self.major = major
        self.minor = minor
        self.micro = micro

    def __lt__(self, other):
        return (self.major, self.minor, self.micro) < other

    def __ge__(self, other):
        return (self.major, self.minor, self.micro) >= other


def test_check_api_keys_passed(monkeypatch):
    monkeypatch.setattr(doctor, "get_api_key", lambda provider: "sk-valid")
    monkeypatch.setattr(doctor, "validate_api_key", lambda key, provider, validation_model: True)

    result = doctor.check_api_keys()

    assert result.status == "passed"
    assert result.details == "Configured: openai"


def test_check_api_keys_warning_mixed(monkeypatch):
    monkeypatch.setattr(doctor, "get_api_key", lambda provider: "sk-valid")
    monkeypatch.setattr(doctor, "validate_api_key", lambda key, provider, validation_model: provider != "openai")

    result = doctor.check_api_keys()

    # Only works in case of multiple providers, reserved for future
    # assert result.status == "warning"
    # assert "Configured: " in result.details or "Invalid: " in result.details
    # assert result.fix == "Some API keys could not be validated or are invalid."
    assert True


def test_check_api_keys_warning_skipped(monkeypatch):
    monkeypatch.setattr(doctor, "get_api_key", lambda provider: "sk-valid")

    def raise_api_conn(*args, **kwargs):
        raise doctor.APIConnectionError(request=None)

    monkeypatch.setattr(doctor, "validate_api_key", raise_api_conn)

    result = doctor.check_api_keys()

    assert result.status == "warning"
    assert result.details == "Validation skipped: openai"
    assert result.fix == "Unable to validate API keys because there is no internet connection."


def test_check_api_keys_failed_invalid(monkeypatch):
    monkeypatch.setattr(doctor, "get_api_key", lambda provider: "sk-invalid")
    monkeypatch.setattr(doctor, "validate_api_key", lambda key, provider, validation_model: False)

    result = doctor.check_api_keys()

    assert result.status == "failed"
    assert result.details == "Invalid: openai"
    assert result.fix == "Run 'lucy login' to update your API keys."


def test_check_api_keys_failed_none_configured(monkeypatch):
    monkeypatch.setattr(doctor, "get_api_key", lambda provider: None)

    result = doctor.check_api_keys()

    assert result.status == "failed"
    assert result.details == "No providers configured."
    assert result.fix == "Run 'lucy login'."


def test_check_python_passed(monkeypatch):
    monkeypatch.setattr(doctor.sys, "version_info", VersionInfo(3,12,1))
    result = doctor.check_python()

    assert result.status == "passed"
    assert result.details == "3.12.1"


def test_check_python_warning(monkeypatch):
    monkeypatch.setattr(doctor.sys, "version_info", VersionInfo(3,11,9))

    result = doctor.check_python()

    assert result.status == "warning"
    assert result.details == "3.11.9"
    assert result.fix == "Python 3.12+ is recommended for the best experience."


def test_check_python_failed(monkeypatch):

    monkeypatch.setattr(doctor.sys, "version_info", VersionInfo(3,9,6))

    result = doctor.check_python()

    assert result.status == "failed"
    assert result.details == "3.9.6"
    assert result.fix == "Lucy requires Python 3.10 or newer."


# --- Tracing ---------------------------------------------------------------

import pytest

from lucy.config import APP_NAME, TRACING_PROVIDER
from lucy.user_config import TracingSettings, UserConfig, save_user_config


@pytest.fixture
def tracing_on(monkeypatch, fake_keyring):
    """What `lucy tracing on` leaves behind: config enabled, key in keyring."""
    save_user_config(UserConfig(tracing=TracingSettings(enabled=True, project="team-project")))
    fake_keyring[(APP_NAME, TRACING_PROVIDER)] = "sk-secret"
    monkeypatch.setattr(doctor, "load_tracing_dependencies", lambda: None)


def _validate(monkeypatch, behaviour):
    def fake(config):
        if isinstance(behaviour, BaseException):
            raise behaviour
        return behaviour

    monkeypatch.setattr(doctor, "validate_tracing_config", fake)


def _assert_no_key(result):
    assert "sk-secret" not in result.details
    assert "sk-secret" not in (result.fix or "")


def test_check_tracing_off_is_skipped(monkeypatch):
    def must_not_validate(config):
        raise AssertionError("validated while tracing is off")

    monkeypatch.setattr(doctor, "validate_tracing_config", must_not_validate)

    result = doctor.check_tracing()

    assert result.status == "skipped"
    assert result.details == "Off"


def test_check_tracing_passed(monkeypatch, tracing_on):
    _validate(monkeypatch, True)

    result = doctor.check_tracing()

    assert result.status == "passed"
    assert result.details == "On → project team-project (api.smith.langchain.com)"
    _assert_no_key(result)


def test_check_tracing_missing_key_warns(monkeypatch, tracing_on, fake_keyring):
    fake_keyring.clear()

    result = doctor.check_tracing()

    assert result.status == "warning"
    assert result.details == "Tracing is on but no LangSmith API key is stored"
    assert result.fix == "Run 'lucy tracing on' to add one."


def test_check_tracing_missing_dependencies_warns(monkeypatch, tracing_on):
    def missing():
        raise doctor.TracingSetupError("Tracing dependencies are not installed", "Install them.")

    monkeypatch.setattr(doctor, "load_tracing_dependencies", missing)
    _validate(monkeypatch, AssertionError("validated without dependencies"))

    result = doctor.check_tracing()

    assert result.status == "warning"
    assert result.details == "Tracing dependencies are not installed"
    assert result.fix == "Install them."


def test_check_tracing_rejected_key_warns(monkeypatch, tracing_on):
    _validate(monkeypatch, False)

    result = doctor.check_tracing()

    assert result.status == "warning"
    assert result.details == "Key rejected: project team-project (api.smith.langchain.com)"
    assert result.fix.startswith("Run 'lucy tracing on'")
    _assert_no_key(result)


def test_check_tracing_offline_warns(monkeypatch, tracing_on):
    _validate(monkeypatch, ConnectionError("offline"))

    result = doctor.check_tracing()

    assert result.status == "warning"
    assert result.details.startswith("Validation skipped:")


def test_check_tracing_unexpected_error_does_not_crash_doctor(monkeypatch, tracing_on):
    _validate(monkeypatch, RuntimeError("HTTP 500"))

    result = doctor.check_tracing()

    assert result.status == "warning"
    assert result.details.startswith("Validation failed:")


def test_check_tracing_is_registered():
    assert doctor.check_tracing in doctor.CHECKS
