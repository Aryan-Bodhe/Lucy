"""User settings stored as TOML in the platform config directory.

Only non-secret settings live here; API keys live in the OS keyring. The file
is created on first write (e.g. by `lucy tracing on`), may be edited by hand,
and is validated on every load so that typos are reported, not ignored.
"""

import os
import tempfile
import tomllib
from pathlib import Path
from urllib.parse import urlparse

import tomli_w
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from lucy.config import APP_NAME, CONFIG_FILE
from lucy.logger import get_logger

logger = get_logger(__name__)

DEFAULT_TRACING_PROJECT = APP_NAME
DEFAULT_TRACING_ENDPOINT = "https://api.smith.langchain.com"

_HEADER = (
    f"# {APP_NAME} settings. Edit by hand or with `lucy tracing on|off`.\n"
    "# API keys are not stored here; they live in your OS keyring.\n\n"
)


class ConfigError(Exception):
    """The config file exists but cannot be read or is invalid."""

    def __init__(self, path: Path, reason: str):
        super().__init__(f"Invalid config file {path}: {reason}")
        self.path = path
        self.reason = reason


class TracingSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    enabled: bool = False
    project: str = DEFAULT_TRACING_PROJECT
    endpoint: str = DEFAULT_TRACING_ENDPOINT

    @field_validator("project")
    @classmethod
    def _non_empty_project(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("endpoint")
    @classmethod
    def _http_endpoint(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"must be an http(s) URL such as {DEFAULT_TRACING_ENDPOINT}")
        return value


class UserConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tracing: TracingSettings = Field(default_factory=TracingSettings)


def describe_validation_error(error: ValidationError) -> str:
    """One line per problem, e.g. 'tracing.enabeld: Extra inputs are not permitted'."""
    problems = []
    for err in error.errors():
        location = ".".join(str(part) for part in err["loc"]) or "(top level)"
        message = err["msg"].removeprefix("Value error, ")
        problems.append(f"{location}: {message}")
    return "; ".join(problems)


def load_user_config(path: Path | None = None) -> UserConfig:
    """Return the saved settings, or defaults if the file does not exist.

    Raises ConfigError if the file exists but is unreadable or invalid; callers
    decide whether that is fatal. Nothing is written here.
    """
    path = path or CONFIG_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return UserConfig()
    except UnicodeDecodeError:
        raise ConfigError(path, "not UTF-8 text") from None
    except OSError as e:
        raise ConfigError(path, f"cannot be read ({e.strerror or e})") from e

    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(path, f"not valid TOML ({e})") from e

    try:
        return UserConfig.model_validate(data)
    except ValidationError as e:
        raise ConfigError(path, describe_validation_error(e)) from e


def save_user_config(user_config: UserConfig, path: Path | None = None) -> None:
    """Write the settings atomically: readers see the old or new file, never half."""
    path = path or CONFIG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    text = _HEADER + tomli_w.dumps(user_config.model_dump(mode="json"))

    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            tmp.write(text)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise

    logger.info("User config saved to %s", path)
