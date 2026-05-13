"""Tests for the /review router endpoints.

Uses the same _FakeSession + dependency-override pattern as test_tracks_list.py.
Action tests stub out the review_actions module functions and assert the route
calls them with the right review_id and surfaces the result.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.deps import get_redis
from app.main import app
from db.session import get_session
from app.services.review_actions import ReviewActionResult


class _NoopRedis:
    async def ping(self):
        return True


class _FakeSession:
    def __init__(self, *, pending_rows=None, single=None, alternates=None):
        self.pending_rows = list(pending_rows or [])
        self.single = single
        self.alternates = list(alternates or [])

    async def execute(self, stmt):
        compiled = str(stmt).lower()

        class _R:
            def __init__(self, rows):
                self._rows = list(rows)

            def all(self):
                return list(self._rows)

            def first(self):
                return self._rows[0] if self._rows else None

            def scalars(self):
                return SimpleNamespace(all=lambda: list(self._rows))

            def scalar_one_or_none(self):
                return self._rows[0] if self._rows else None

        if "review_queue" in compiled and "candidates" in compiled and "where review_queue.id =" in compiled:
            # Single-review join query in GET /review/{id}
            return _R([self.single] if self.single else [])
        if "candidates" in compiled and "where candidates.track_id =" in compiled:
            return _R(self.alternates)
        if "review_queue" in compiled:
            return _R(self.pending_rows)
        return _R([])


def _client_with(session: _FakeSession) -> TestClient:
    async def _override_session():
        yield session

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_redis] = lambda: _NoopRedis()
    return TestClient(app)


def teardown_function(_fn):
    app.dependency_overrides.clear()


def _entry(reason="confidence_gap", candidate_id=None):
    return SimpleNamespace(
        id=uuid.uuid4(),
        track_id=uuid.uuid4(),
        candidate_id=candidate_id or uuid.uuid4(),
        reason=reason,
        status="pending",
        queued_at=datetime.now(timezone.utc),
    )


def _track(artist="A", title="T (Extended Mix)", status_val="scored"):
    return SimpleNamespace(
        id=uuid.uuid4(),
        artist=artist,
        title=title,
        status=SimpleNamespace(value=status_val),
        duration_ms=200_000,
        created_at=datetime.now(timezone.utc),
    )


def _cand(uploader="u", filename="a-t-extended-mix.flac", score=90):
    return SimpleNamespace(
        id=uuid.uuid4(),
        uploader=uploader,
        filename=filename,
        bitrate=1000,
        codec="flac",
        score=score,
        confidence=0.5,
    )


def test_list_review_returns_pending_rows():
    entry = _entry()
    track = _track()
    cand = _cand()
    session = _FakeSession(pending_rows=[(entry, track, cand)])
    client = _client_with(session)

    resp = client.get("/review")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["review_id"] == str(entry.id)
    assert item["artist"] == "A"
    assert item["mix_type"] == "Extended"
    assert item["score"] == 90
    assert item["candidate"]["filename"] == "a-t-extended-mix.flac"


def test_get_review_detail_includes_alternates():
    entry = _entry()
    track = _track()
    chosen = _cand(filename="a-t-extended-mix.flac", score=90)
    alt = _cand(uploader="u2", filename="a-t-club-mix.flac", score=80)
    session = _FakeSession(single=(entry, track, chosen), alternates=[chosen, alt])
    client = _client_with(session)

    resp = client.get(f"/review/{entry.id}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["review_id"] == str(entry.id)
    assert len(body["alternates"]) == 2
    assert body["alternates"][0]["score"] >= body["alternates"][1]["score"]


def test_get_review_detail_404_when_missing():
    session = _FakeSession(single=None)
    client = _client_with(session)
    resp = client.get(f"/review/{uuid.uuid4()}")
    assert resp.status_code == 404


@pytest.mark.parametrize(
    "action,expected_decision",
    [("approve", "approved"), ("reject", "rejected"), ("archive", "archived")],
)
def test_post_review_action(action, expected_decision):
    entry = _entry()
    track = _track()
    chosen = _cand()
    session = _FakeSession(single=(entry, track, chosen))
    client = _client_with(session)

    fake_result = ReviewActionResult(
        review_id=entry.id,
        decision=expected_decision,
        track_status="scored" if action != "reject" else "rejected",
    )

    with patch(f"app.routes.review.{action}_review", new=AsyncMock(return_value=fake_result)):
        resp = client.post(f"/review/{entry.id}/{action}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["decision"] == expected_decision
    assert body["review_id"] == str(entry.id)


def test_post_action_unknown_review_is_404():
    session = _FakeSession()
    client = _client_with(session)
    with patch(
        "app.routes.review.approve_review",
        new=AsyncMock(side_effect=LookupError("missing")),
    ):
        resp = client.post(f"/review/{uuid.uuid4()}/approve")
    assert resp.status_code == 404


def test_post_action_cross_decision_conflict_is_409():
    session = _FakeSession()
    client = _client_with(session)
    with patch(
        "app.routes.review.approve_review",
        new=AsyncMock(side_effect=ValueError("review X already decided as 'rejected'; cannot approve")),
    ):
        resp = client.post(f"/review/{uuid.uuid4()}/approve")
    assert resp.status_code == 409


def test_post_action_value_error_other_is_400():
    session = _FakeSession()
    client = _client_with(session)
    with patch(
        "app.routes.review.approve_review",
        new=AsyncMock(side_effect=ValueError("approve_review: review row has no candidate_id")),
    ):
        resp = client.post(f"/review/{uuid.uuid4()}/approve")
    assert resp.status_code == 400
