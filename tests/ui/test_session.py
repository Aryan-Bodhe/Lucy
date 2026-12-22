from datetime import UTC, datetime
from uuid import uuid4

from rich.console import Console

from lucy.session.models import SessionMetadata, SessionsList, SessionSummary, UsageMetrics
from lucy.ui.session import SessionUI


def _summary(title: str, hour: int, costs: dict[str, float]) -> SessionSummary:
    return SessionSummary(
        session_id=uuid4(),
        metadata=SessionMetadata(
            session_title=title,
            started_at=datetime(2026, 12, 1, hour, tzinfo=UTC),
            usage={model: UsageMetrics(total_tokens=100, cost_usd=cost) for model, cost in costs.items()},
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


def test_rows_are_numbered_one_by_one_and_the_footer_counts_them():
    lines = _render(
        [_summary("Newer", 12, {"gpt-5.4-mini": 0.01}), _summary("Older", 10, {"gpt-5.4-mini": 0.02})],
        total=2,
    )

    rows = [line for line in lines if line[:3].strip().rstrip(".").isdigit()]
    assert [row.split(" ")[0] for row in rows] == ["1.", "2."]
    assert "Newer" in rows[0] and "Older" in rows[1]
    assert "Found 2 saved session(s)." in lines


def test_a_session_shows_its_cost_across_every_model_it_used():
    lines = _render([_summary("Switched", 12, {"gpt-5.4-mini": 0.01, "gpt-older": 0.02})], total=1)

    assert any("Switched" in line and "$ 0.0300" in line for line in lines)


def test_the_footer_says_when_only_the_latest_are_shown():
    lines = _render([_summary("A", 12, {"gpt-5.4-mini": 0.01})], total=25, requested=1)

    assert "Found 25 saved session(s). Showing only the 1 latest." in lines


def test_no_sessions_reads_as_none_found():
    lines = _render([], total=0)

    assert any("No saved sessions found." in line for line in lines)
    assert "Available Sessions" not in lines
