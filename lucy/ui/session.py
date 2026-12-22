from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.prompt import Prompt

from lucy.session.manager import SessionManager

from lucy.config import MODEL
from lucy.ui.theme import SUCCESS, ERROR, PRIMARY, DEFAULT
from lucy.ui.constants import TICK, CROSS, SDOT, HDOT


class SessionUI:
    def __init__(self, console: Console):
        self.console = console
        self.session_mgr = SessionManager()

    def render_sessions_flow(self):
        self.console.print()
        self.console.print(
            Panel.fit(
                f"[{DEFAULT}]Scanning saved Lucy sessions...[{DEFAULT}]",
                title="Lucy Sessions",
                style=PRIMARY,
            )
        )
        self.console.print()

        sessions_list = self.session_mgr.list_sessions()
        # A session with no model usage never got a request (Lucy was opened and
        # closed): leave it out before numbering, so the rows read 1, 2, 3.
        sessions = [
            session
            for session in sessions_list.sessions
            if session.metadata.usage.get(MODEL)
        ]
        left_out = len(sessions_list.sessions) - len(sessions)

        if not sessions:
            self.console.print(
                f"[{ERROR}]{CROSS}[/] No saved sessions found."
            )
            self.console.print()
            return

        self.console.print("[bold]Available Sessions[/bold]\n")

        for idx, session in enumerate(sessions, start=1):
            s_time = session.metadata.started_at.astimezone().strftime(f"%H:%M {HDOT} %d %b %Y")
            usage_cost = session.metadata.usage[MODEL].cost_usd

            self.console.print(
                f"[bold]{idx:>2}.[/] "
                f"{escape(session.metadata.session_title or 'Untitled')} [dim]{str(session.session_id)[:8]}[/dim] "
                f"[dim]({s_time} {HDOT} ${usage_cost: .4f})[/dim]"
            )

        self.console.rule()
        self.console.print()
        shown, total = len(sessions), sessions_list.total_count
        if total <= sessions_list.requested_count:
            summary = f"Found {shown} saved session(s)"
        elif left_out:
            summary = f"Showing {shown} of the latest {sessions_list.requested_count} ({total} saved)"
        else:
            summary = f"Showing the latest {shown} of {total} saved sessions"
        if left_out:
            summary += f"; {left_out} with no requests left out"
        self.console.print(f"{summary}.\n")
