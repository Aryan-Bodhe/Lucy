from rich.console import Console
from rich.markdown import Markdown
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
        # The model answers in Markdown: render it, so bold, lists and code
        # fences don't show as raw symbols. A Markdown block can't start
        # mid-line, so the prefix gets a line of its own.
        self.console.print(f"[bold {PRIMARY}]{AGENT_NAME} ❯[/bold {PRIMARY}]")
        self.console.print(Markdown(response))

    def render_signoff(self, text: str):
        # One line of Lucy's own, not a model answer: kept beside the prefix.
        self.console.print(
            f"[bold {PRIMARY}]{AGENT_NAME} ❯ [/bold {PRIMARY}]",
            end=""
        )
        self.console.print(text)

    def render_error(self, error_msg: str):
        # Escape: messages are plain text and may contain brackets,
        # e.g. "pip install 'lucy-code[tracing]'".
        self.console.print(
            f"[bold {ERROR}]{AGENT_NAME} ❯  {escape(error_msg)}[/bold {ERROR}]",
        )
