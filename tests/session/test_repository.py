from datetime import UTC, datetime
from uuid import uuid4

import pytest

from lucy.session.models import SessionMetadata, UsageMetrics
from lucy.session.repository import SessionRepository


def _make_session_dir(base, session_id, started_at, answered=True):
    path = base / str(session_id)
    path.mkdir(parents=True, exist_ok=True)
    usage = {"gpt-5.4-mini": UsageMetrics(total_tokens=10, cost_usd=0.001)} if answered else {}
    metadata = SessionMetadata(started_at=started_at, usage=usage)
    (path / "metadata.json").write_text(metadata.model_dump_json(indent=2), encoding="utf-8")
    (path / "transcript.jsonl").write_text("", encoding="utf-8")
    return path


def test_open_session_initialises_store_and_files(sessions_dir):
    repo = SessionRepository()
    session_id = uuid4()

    store = repo.open_session(session_id)

    assert store.session_id == session_id
    assert store.path.exists()
    assert store.metadata_file.exists()
    assert store.transcript_file.exists()


def test_get_metadata_returns_summary(sessions_dir):
    repo = SessionRepository()
    session_id = uuid4()
    started_at = datetime(2026, 7, 29, 9, 0, tzinfo=UTC)
    _make_session_dir(sessions_dir, session_id, started_at)

    summary = repo._get_session_summary(sessions_dir / str(session_id))

    assert summary.session_id == session_id
    assert summary.metadata.started_at == started_at


def test_list_sessions_sorts_by_started_at_and_applies_limit(sessions_dir):
    repo = SessionRepository()

    older = uuid4()
    middle = uuid4()
    newer = uuid4()

    _make_session_dir(sessions_dir, newer, datetime(2026, 7, 29, 12, 0, tzinfo=UTC))
    _make_session_dir(sessions_dir, older, datetime(2026, 7, 29, 8, 0, tzinfo=UTC))
    _make_session_dir(sessions_dir, middle, datetime(2026, 7, 29, 10, 0, tzinfo=UTC))

    result = repo.list_sessions(limit=2)

    assert [s.session_id for s in result.sessions] == [newer, middle]
    assert result.total_count == 3
    assert result.requested_count == 2



def test_list_sessions_respects_hard_limit(sessions_dir):
    repo = SessionRepository()
    repo.ITERDIR_HARD_LIMIT = 1

    ids = [uuid4() for _ in range(4)]
    for index, sid in enumerate(ids):
        _make_session_dir(
            sessions_dir,
            sid,
            datetime(2026, 7, 29, 8 + index, 0, tzinfo=UTC),
        )

    result = repo.list_sessions(limit=10)

    assert len(result.sessions) == 1
    assert result.total_count == 1


def test_list_sessions_leaves_out_unanswered_sessions_before_taking_the_latest(sessions_dir):
    repo = SessionRepository()

    answered_old = uuid4()
    answered_new = uuid4()
    unanswered = uuid4()
    _make_session_dir(sessions_dir, answered_old, datetime(2026, 7, 29, 8, 0, tzinfo=UTC))
    _make_session_dir(sessions_dir, answered_new, datetime(2026, 7, 29, 10, 0, tzinfo=UTC))
    _make_session_dir(sessions_dir, unanswered, datetime(2026, 7, 29, 12, 0, tzinfo=UTC), answered=False)

    result = repo.list_sessions(limit=2)

    assert [s.session_id for s in result.sessions] == [answered_new, answered_old]
    assert result.total_count == 2
