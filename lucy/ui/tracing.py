from getpass import getpass

from keyring.errors import KeyringError
from pydantic import ValidationError
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.prompt import Confirm

from lucy import tracing, user_config
from lucy.config import APP_NAME
from lucy.ui.theme import *
from lucy.ui.constants import *

from lucy.logger import get_logger

logger = get_logger(__name__)

KEY_PAGE = "https://smith.langchain.com (Settings → API Keys)"
EU_ENDPOINT = "https://eu.api.smith.langchain.com"
PRIVACY_NOTE = "Traces include your prompts, file contents read by tools, and command output."
TITLE = f"{APP_NAME} Tracing"

# Results of checking a key with LangSmith
ACCEPTED, REJECTED, OFFLINE, FAILED = "accepted", "rejected", "offline", "failed"


class TracingUI:
    """`lucy tracing on|off|status`, plus the startup notice for traced sessions."""

    def __init__(self, console: Console):
        self.console = console

    def render_tracing_flow(
        self,
        action: str = "status",
        project: str | None = None,
        endpoint: str | None = None,
        forget_key: bool = False,
    ):
        self.console.print()
        match action:
            case "on":
                self._turn_on(project, endpoint)
            case "off":
                self._turn_off(forget_key)
            case _:
                self._show_status()

    def render_active_notice(self, config: tracing.TracingConfig):
        self.console.print(
            f"[dim]{SDOT} Tracing to LangSmith → project "
            f"{escape(config.project)} ({escape(config.host)})[/dim]\n"
        )

    # ---------- on ----------

    def _turn_on(self, project: str | None, endpoint: str | None):
        cfg = self._load_config()
        if cfg is None:
            return
        settings = cfg.tracing

        try:
            if project is not None:
                settings.project = project
            if endpoint is not None:
                settings.endpoint = endpoint
        except ValidationError as e:
            self._error(user_config.describe_validation_error(e))
            return

        try:
            tracing.load_tracing_dependencies()
        except tracing.TracingSetupError as e:
            self._error(e.problem, e.fix)
            return

        if self._ensure_key(settings) is None:
            return

        settings.enabled = True
        if not self._save_config(cfg):
            return

        self.console.print(
            Panel.fit(
                f"[bold {SUCCESS}]{SDOT} Tracing is on.[/bold {SUCCESS}]\n\n"
                f"Project:  [bold {ACCENT}]{escape(settings.project)}[/bold {ACCENT}]\n"
                f"Endpoint: {escape(settings.endpoint)}\n\n"
                f"Each {APP_NAME} session appears as a thread in LangSmith.\n"
                f"[{WARNING}]{PRIVACY_NOTE}[/{WARNING}]\n\n"
                f"Run [bold {ACCENT}]lucy tracing off[/bold {ACCENT}] to stop.",
                title=TITLE,
                border_style=SUCCESS,
            )
        )
        self._render_override_note(enabled=True)

    def _ensure_key(self, settings) -> str | None:
        """Return a verified key, prompting for one if needed. None means abort."""
        try:
            stored = tracing.get_tracing_key()
        except KeyringError as e:
            self._error("Cannot access the OS keyring", str(e) or None)
            return None

        if stored:
            result = self._check_key(stored, settings)
            if result == ACCEPTED:
                return stored
            if result == OFFLINE:
                self._warning(
                    f"Couldn't reach LangSmith at {_host(settings)} to re-check your stored key. "
                    "Using it anyway."
                )
                return stored
            if result == FAILED:
                return None
            self._warning(f"LangSmith ({_host(settings)}) rejected your stored key. Enter a new one.")
            return self._prompt_for_key(settings)

        self.console.print(
            Panel.fit(
                f"[bold {PRIMARY}]Set up LangSmith tracing[/bold {PRIMARY}]\n\n"
                f"{APP_NAME} will send a trace of each session to your LangSmith account:\n"
                "model calls, tool calls and token usage, grouped by session.\n\n"
                f"[{WARNING}]{PRIVACY_NOTE}[/{WARNING}]\n\n"
                "You'll need a LangSmith API key. It is verified, then stored in\n"
                "your OS keyring, never in a file.",
                title=TITLE,
                border_style=PRIMARY,
            )
        )
        self.console.print(f"[dim]You can create one at:[/dim] {KEY_PAGE}\n")

        if not Confirm.ask("Do you already have a LangSmith API key?", default=True):
            self.console.print(
                f"\nCreate one first, then run [bold {ACCENT}]lucy tracing on[/bold {ACCENT}] again.\n"
            )
            return None

        return self._prompt_for_key(settings)

    def _prompt_for_key(self, settings) -> str | None:
        while True:
            api_key = getpass(
                f"{HDOT} LangSmith API key (paste and hit Enter, empty to cancel): "
            ).strip()

            if not api_key:
                self.console.print(f"[dim]{SDOT} Cancelled. Tracing settings are unchanged.[/dim]\n")
                return None

            result = self._check_key(api_key, settings)

            if result == REJECTED:
                self._error(
                    f"LangSmith ({_host(settings)}) rejected that key.",
                    "Check it and try again. If your account is in the EU region, run "
                    f"'lucy tracing on --endpoint {EU_ENDPOINT}'.",
                )
                continue

            if result == OFFLINE:
                self._error(
                    f"Can't reach LangSmith at {_host(settings)} to verify the key. It was not saved.",
                    "Check your connection and the endpoint, then try again.",
                )
                return None

            if result == FAILED:
                return None

            try:
                tracing.store_tracing_key(api_key)
            except KeyringError as e:
                self._error("Key verified, but storing it in the OS keyring failed", str(e) or None)
                return None

            self.console.print(f"[{SUCCESS}]{SDOT} Key verified and saved to your OS keyring.[/{SUCCESS}]\n")
            return api_key

    def _check_key(self, api_key: str, settings) -> str:
        config = tracing.TracingConfig(
            endpoint=settings.endpoint, project=settings.project, api_key=api_key
        )
        self.console.print(f"[dim]{SDOT} Verifying with LangSmith...[/dim]")
        try:
            accepted = tracing.validate_tracing_config(config)
        except ConnectionError:
            return OFFLINE
        except Exception:
            logger.exception("LangSmith key verification failed")
            self._error(
                "LangSmith returned an unexpected error while verifying the key.",
                f"Try again later; details are in the {APP_NAME} log.",
            )
            return FAILED
        return ACCEPTED if accepted else REJECTED

    # ---------- off ----------

    def _turn_off(self, forget_key: bool):
        cfg = self._load_config()
        if cfg is None:
            return

        was_on = cfg.tracing.enabled
        if was_on:
            cfg.tracing.enabled = False
            if not self._save_config(cfg):
                return

        lines = [
            f"[bold {SUCCESS}]{SDOT} Tracing is off.[/bold {SUCCESS}]"
            if was_on
            else f"[{WARNING}]{SDOT} Tracing was already off.[/{WARNING}]"
        ]

        try:
            if forget_key:
                removed = tracing.delete_tracing_key()
                lines.append(
                    "Your LangSmith API key was removed from the OS keyring."
                    if removed
                    else "No LangSmith API key was stored."
                )
            elif tracing.get_tracing_key() is not None:
                lines.append(
                    "Your LangSmith API key stays in the OS keyring, so turning tracing\n"
                    f"back on won't ask for it. [bold {ACCENT}]lucy tracing off --forget-key[/bold {ACCENT}] removes it."
                )
        except KeyringError as e:
            lines.append(f"[{ERROR}]Could not access the OS keyring: {escape(str(e))}[/{ERROR}]")

        self.console.print(Panel.fit("\n\n".join(lines), title=TITLE, border_style=SUCCESS))
        self._render_override_note(enabled=False)

    # ---------- status ----------

    def _show_status(self):
        cfg = self._load_config()
        if cfg is None:
            return
        settings = cfg.tracing

        on = tracing.tracing_enabled(settings)
        state = f"[bold {SUCCESS}]On[/bold {SUCCESS}]" if on else "[bold]Off[/bold]"
        if tracing.tracing_override() is not None:
            state += f" [dim](forced by {tracing.TRACING_ENV_VAR} in this shell)[/dim]"

        try:
            key = "Stored in OS keyring" if tracing.get_tracing_key() else "Not stored"
        except KeyringError:
            key = f"[{ERROR}]OS keyring unavailable[/{ERROR}]"

        self.console.print(
            Panel.fit(
                f"Status:   {state}\n"
                f"Project:  {escape(settings.project)}\n"
                f"Endpoint: {escape(settings.endpoint)}\n"
                f"API key:  {key}\n"
                f"Config:   [dim]{escape(str(user_config.CONFIG_FILE))}[/dim]",
                title=TITLE,
                border_style=PRIMARY,
            )
        )
        self.console.print(
            f"[dim]Run [bold]lucy doctor[/bold] to verify the key with LangSmith.[/dim]\n"
        )

    # ---------- helpers ----------

    def _load_config(self):
        try:
            return user_config.load_user_config()
        except user_config.ConfigError as e:
            self._error(
                f"Config file {e.path} is invalid: {e.reason}",
                "Fix or delete it, then try again.",
            )
            return None

    def _save_config(self, cfg) -> bool:
        try:
            user_config.save_user_config(cfg)
            return True
        except OSError as e:
            logger.exception("Saving user config failed")
            self._error(f"Could not save {user_config.CONFIG_FILE}", e.strerror or str(e))
            return False

    def _render_override_note(self, enabled: bool):
        override = tracing.tracing_override()
        if override is not None and override != enabled:
            forced = "on" if override else "off"
            self._warning(
                f"{tracing.TRACING_ENV_VAR} is set in this shell and still forces tracing {forced} here."
            )

    def _error(self, problem: str, fix: str | None = None):
        self.console.print(f"[bold {ERROR}]{SDOT} {escape(problem)}[/bold {ERROR}]")
        if fix:
            self.console.print(f"  {escape(fix)}")
        self.console.print()

    def _warning(self, message: str):
        self.console.print(f"[{WARNING}]{SDOT} {escape(message)}[/{WARNING}]\n")


def _host(settings) -> str:
    return tracing.endpoint_host(settings.endpoint)
