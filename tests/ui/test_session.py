from datetime import UTC, datetime
from uuid import uuid4

from rich.console import Console

from lucy.config import MODEL
from lucy.session.models import SessionMetadata, SessionsList, SessionSummary, UsageMetrics
from lucy.ui.session import SessionUI


def _summary(title: str, hour: int, used: bool) -> SessionSummary:
    usage = {MODEL: UsageMetrics(total_tokens=100, cost_usd=0.01)} if used else {}
    return SessionSummary(
        session_id=uuid4(),
        metadata=SessionMetadata(
            session_title=title,
            started_at=datetime(2026, 12, 1, hour, tzinfo=UTC),
            usage=usage,
        ),
    )


class _Sessions:
    def __init__(self, sessions_list: SessionsList):
        self.sessions_list = sessions_list

    def list_sessions(self, limit: int = 10) -> SessionsList:
        return self.sessions_list


def _render(sessions: list[SessionSummary], total: int, requested: int = 10) -> list[str]:
    console = Console(record=True, width=160, force_terminal=False)
    ui = SessionUI(console)
    ui.session_mgr = _Sessions(
        SessionsList(sessions=sessions, total_count=total, requested_count=requested)
    )
    ui.render_sessions_flow()
    return [line.strip() for line in console.export_text().splitlines()]


def test_a_session_with_no_usage_takes_no_number():
    lines = _render(
        [_summary("Newer", 12, True), _summary("Opened and closed", 11, False), _summary("Older", 10, True)],
        total=3,
    )

    rows = [line for line in lines if line[:3].strip().rstrip(".").isdigit()]
    assert [row.split(" ")[0] for row in rows] == ["1.", "2."]
    assert "Newer" in rows[0] and "Older" in rows[1]
    assert not any("Opened and closed" in line for line in lines)
    assert "Found 2 saved session(s); 1 with no requests left out." in lines


def test_the_footer_counts_the_rows_shown_when_only_the_latest_are_listed():
    lines = _render(
        [_summary("A", 12, True), _summary("B", 11, False)],
        total=25,
        requested=2,
    )

    assert "Showing 1 of the latest 2 (25 saved); 1 with no requests left out." in lines


def test_with_none_left_out_the_footer_reads_as_before():
    lines = _render([_summary("A", 12, True), _summary("B", 11, True)], total=25, requested=2)

    assert "Showing the latest 2 of 25 saved sessions." in lines


def test_only_sessions_with_no_usage_reads_as_none_found():
    lines = _render([_summary("Opened and closed", 11, False)], total=1)

    assert any("No saved sessions found." in line for line in lines)
    assert "Available Sessions" not in lines
