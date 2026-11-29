from argparse import Namespace

from lucy.ui.core import ui
from lucy.cli.app import run_app

SUBCOMMANDS = {
    "login" :   "Login with an API key",
    "logout":   "Remove your stored API key",
    "doctor":   "Diagnose your installation",
    "sessions": "View and resume past sessions",
    "tracing":  "Turn LangSmith tracing on or off, or show its status",
    "usage" :   "Get usage statistics (coming soon)"
}

def dispatch_command(args: Namespace):
    match args.command:
        case "login":
            ui.auth.render_login_flow()

        case "logout":
            ui.auth.render_logout_flow()

        case "doctor":
            ui.doctor.render_doctor_flow()

        case "sessions":
            ui.session.render_sessions_flow()

        case "tracing":
            ui.tracing.render_tracing_flow(
                action=getattr(args, "action", None) or "status",
                project=getattr(args, "project", None),
                endpoint=getattr(args, "endpoint", None),
                forget_key=getattr(args, "forget_key", False),
            )

        case _:
            run_app()