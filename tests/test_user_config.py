import os
import tomllib

import pytest
from pydantic import ValidationError

from lucy import user_config
from lucy.config import APP_NAME
from lucy.user_config import (
    DEFAULT_TRACING_ENDPOINT,
    DEFAULT_TRACING_PROJECT,
    ConfigError,
    TracingSettings,
    UserConfig,
    load_user_config,
    save_user_config,
)


@pytest.fixture
def path():
    # conftest points CONFIG_FILE at a per-test temporary location
    return user_config.CONFIG_FILE


def write(path, text, mode="w"):
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode == "wb":
        path.write_bytes(text)
    else:
        path.write_text(text)


def test_missing_file_gives_defaults_and_writes_nothing(path):
    config = load_user_config()

    assert config == UserConfig()
    assert config.tracing.enabled is False
    assert config.tracing.project == DEFAULT_TRACING_PROJECT == APP_NAME
    assert config.tracing.endpoint == DEFAULT_TRACING_ENDPOINT
    assert not path.exists()


def test_save_then_load_round_trips(path):
    original = UserConfig(
        tracing=TracingSettings(enabled=True, project="team-project", endpoint="https://eu.api.smith.langchain.com")
    )

    save_user_config(original)

    assert load_user_config() == original
    text = path.read_text()
    assert text.startswith("# Lucy settings.")
    assert tomllib.loads(text) == {
        "tracing": {"enabled": True, "project": "team-project", "endpoint": "https://eu.api.smith.langchain.com"}
    }


def test_save_creates_parent_dirs_and_leaves_no_temp_files(path):
    save_user_config(UserConfig())

    assert sorted(os.listdir(path.parent)) == ["config.toml"]


def test_failed_write_keeps_old_file_and_cleans_up(path, monkeypatch):
    save_user_config(UserConfig(tracing=TracingSettings(project="old")))

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(user_config.os, "replace", fail)

    with pytest.raises(OSError):
        save_user_config(UserConfig(tracing=TracingSettings(project="new")))

    assert load_user_config().tracing.project == "old"
    assert sorted(os.listdir(path.parent)) == ["config.toml"]


def test_hand_edited_partial_file_fills_defaults(path):
    write(path, "[tracing]\nenabled = true\n")

    settings = load_user_config().tracing

    assert settings.enabled is True
    assert settings.project == DEFAULT_TRACING_PROJECT


def test_endpoint_trailing_slash_is_normalised(path):
    write(path, '[tracing]\nendpoint = "https://eu.api.smith.langchain.com/"\n')
    assert load_user_config().tracing.endpoint == "https://eu.api.smith.langchain.com"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("[tracing]\nenabeld = true\n", "tracing.enabeld: Extra inputs are not permitted"),
        ("[tracng]\n", "tracng: Extra inputs are not permitted"),
        ('[tracing]\nenabled = "sometimes"\n', "tracing.enabled"),
        ('[tracing]\nproject = "  "\n', "tracing.project: must not be empty"),
        ('[tracing]\nendpoint = "api.smith.langchain.com"\n', "tracing.endpoint: must be an http(s) URL"),
        ("[tracing\n", "not valid TOML"),
    ],
)
def test_invalid_files_raise_config_error_naming_the_problem(path, text, expected):
    write(path, text)

    with pytest.raises(ConfigError) as info:
        load_user_config()

    assert info.value.path == path
    assert expected in info.value.reason


def test_non_utf8_file_raises_config_error(path):
    write(path, b"\xff\xfe\x00", mode="wb")

    with pytest.raises(ConfigError, match="not UTF-8"):
        load_user_config()


def test_assignment_is_validated():
    settings = TracingSettings()
    with pytest.raises(ValidationError):
        settings.endpoint = "not a url"
    assert settings.endpoint == DEFAULT_TRACING_ENDPOINT
