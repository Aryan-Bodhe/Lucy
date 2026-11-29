from rich.console import Console
from rich.markup import escape

from lucy.ui.theme import *
from lucy.ui.constants import *

from lucy.logger import get_logger

from lucy.config import AGENT_NAME

logger = get_logger(__name__)


class ResponseUI:
    def __init__(self, console: Console):
        self.console = console

    def render_response(self, response: str):
        self.console.print(
            f"[bold {PRIMARY}]{AGENT_NAME} ❯ [/bold {PRIMARY}]",
            end=""
        )
        self.console.print(response)

    def render_error(self, error_msg: str):
        # Escape: messages are plain text and may contain brackets,
        # e.g. "pip install 'lucy-code[tracing]'".
        self.console.print(
            f"[bold {ERROR}]{AGENT_NAME} ❯  {escape(error_msg)}[/bold {ERROR}]",
        )
