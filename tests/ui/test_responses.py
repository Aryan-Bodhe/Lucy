from rich.console import Console

from lucy.ui.responses import ResponseUI


def test_render_error_shows_bracketed_text_verbatim():
    console = Console(record=True, width=120, force_terminal=False)

    ResponseUI(console).render_error("Install them with: pip install 'lucy-code[tracing]'.")

    assert "pip install 'lucy-code[tracing]'." in console.export_text()


def test_render_response_renders_markdown_instead_of_printing_its_symbols():
    console = Console(record=True, width=120, force_terminal=False)

    ResponseUI(console).render_response("It is **done**.\n\n```python\nprint('hi')\n```\n\n- one\n- two")

    text = console.export_text()
    assert "done" in text and "print('hi')" in text
    assert "**" not in text
    assert "```" not in text
    # The prefix sits on its own line, above the answer.
    assert text.splitlines()[0].strip() == "Lucy ❯"


def test_render_signoff_stays_on_the_prefix_line():
    console = Console(record=True, width=120, force_terminal=False)

    ResponseUI(console).render_signoff("Signing off.")

    assert console.export_text().strip() == "Lucy ❯ Signing off."
