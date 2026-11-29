import os

# Set necessary environment vars before any imports
os.environ.setdefault("BYPASS_TOOL_CONSENT", "true")
os.environ.setdefault("EDITOR_DISABLE_BACKUP", "true")

import argparse
from lucy.logger import get_logger
from lucy.ui.core import ui
from lucy.cli.dispatcher import dispatch_command, SUBCOMMANDS
from lucy.config import VERSION
from lucy.user_config import DEFAULT_TRACING_PROJECT

logger = get_logger(__name__)

def parse_args():
    parser = argparse.ArgumentParser(
        prog="lucy",
        description="Lucy — Your AI coding copilot.",
    )

    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"Lucy v{VERSION}",
    )

    subparsers = parser.add_subparsers(dest="command")

    parsers = {
        command: subparsers.add_parser(name=command, help=helptext)
        for command, helptext in SUBCOMMANDS.items()
    }
    _add_tracing_actions(parsers["tracing"])

    args = parser.parse_args()
    return args

def _add_tracing_actions(parser: argparse.ArgumentParser):
    actions = parser.add_subparsers(dest="action")

    on = actions.add_parser(
        "on",
        help="Turn tracing on; asks for and verifies a LangSmith API key if none is stored",
    )
    on.add_argument("--project", help=f"LangSmith project to send traces to (default: {DEFAULT_TRACING_PROJECT})")
    on.add_argument(
        "--endpoint",
        help="LangSmith API URL, e.g. https://eu.api.smith.langchain.com for the EU region",
    )

    off = actions.add_parser("off", help="Turn tracing off")
    off.add_argument(
        "--forget-key",
        action="store_true",
        help="Also remove the stored LangSmith API key from the OS keyring",
    )

    actions.add_parser("status", help="Show tracing settings (default)")


def main():
    try:
        args = parse_args()
        dispatch_command(args)

    except KeyboardInterrupt:
        logger.info("User exited application")

    except Exception:
        ui.responses.render_error("An unexpected error occurred. Please retry.")
        logger.exception("Unexpected error occurred")
