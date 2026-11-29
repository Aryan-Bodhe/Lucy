from rich.console import Console

from lucy.ui.responses import ResponseUI


def test_render_error_shows_bracketed_text_verbatim():
    console = Console(record=True, width=120, force_terminal=False)

    ResponseUI(console).render_error("Install them with: pip install 'lucy-code[tracing]'.")

    assert "pip install 'lucy-code[tracing]'." in console.export_text()
