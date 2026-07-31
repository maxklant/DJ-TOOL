"""Tests for /system/audit-disk and /system/stats.

These endpoints don't write — they're read-only reconciliation/status views.
We mock the session + redis dependencies and verify the contracts.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.deps import get_redis
from app.main import app
from db.enums import TrackStatus
from db.session import get_session


class _StubResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def all(self):
        return list(self._rows)


class _AuditStubSession:
    """Returns an outer-join row list. Each row is `(Track, Optional[Download])`."""

    def __init__(self, rows):
        self._rows = rows

    async def execute(self, _stmt):
        return _StubResult(self._rows)


class _StatsStubSession:
    """Routes status-histogram and exports-per-hour queries to canned data."""

    def __init__(self, status_counts, hourly_exports):
        self._status_counts = status_counts
        self._hourly_exports = hourly_exports

    async def execute(self, stmt):
        compiled = str(stmt).lower()
        if "date_trunc" in compiled and "downloaded_at" in compiled:
            return _StubResult(self._hourly_exports)
        if "group by" in compiled and "tracks.status" in compiled:
            return _StubResult(self._status_counts)
        return _StubResult([])


class _FakeRedis:
    """Stub for the heartbeat TTL probe. `ttls` maps worker name → seconds
    remaining; -2 means missing (Redis convention)."""

    def __init__(self, ttls):
        self._ttls = ttls

    async def ttl(self, key):
        worker = key.replace("worker:heartbeat:", "")
        return self._ttls.get(worker, -2)

    async def get(self, _key):
        return None  # no active gear slots in tests

    async def ping(self):
        return True


def _make_track(*, exported=True, with_path=True):
    return SimpleNamespace(
        id=uuid.uuid4(),
        artist="Artist",
        title="Title",
        status=TrackStatus.EXPORTED if exported else TrackStatus.DISCOVERED,
        file_path=("/downloads/x.flac" if with_path else None),
    )


def _make_download(track, *, file_path=None):
    return SimpleNamespace(
        id=uuid.uuid4(),
        track_id=track.id,
        file_path=file_path or "/downloads/x.flac",
    )


def _client_with_audit(session, redis=None):
    async def _override_session():
        yield session

    app.dependency_overrides[get_session] = _override_session
    if redis is None:
        redis = _FakeRedis({})
    app.dependency_overrides[get_redis] = lambda: redis
    return TestClient(app)


def teardown_function(_fn):
    app.dependency_overrides.clear()


# ----------------------------- audit-disk ---------------------------------


def test_audit_disk_clean_result_no_discrepancies(monkeypatch):
    """Every exported track has a Download row with a file that 'exists'."""
    t1 = _make_track()
    t2 = _make_track()
    d1 = _make_download(t1)
    d2 = _make_download(t2)
    session = _AuditStubSession([(t1, d1), (t2, d2)])

    # Force `Path.exists` to True so the audit accepts every file. Also
    # short-circuit shutil.disk_usage which would otherwise reject our
    # SimpleNamespace path stub.
    monkeypatch.setattr("app.routes.system.Path", _make_existing_path)
    monkeypatch.setattr(
        "app.routes.system.shutil.disk_usage",
        lambda _p: SimpleNamespace(free=1000, total=2000, used=1000),
    )

    client = _client_with_audit(session)
    resp = client.get("/system/audit-disk")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["exported_tracks"] == 2
    assert body["exported_with_download"] == 2
    assert body["discrepancies"] == []


def test_audit_disk_reports_missing_on_disk(monkeypatch):
    """Download row exists but the file is gone."""
    t = _make_track()
    d = _make_download(t)
    session = _AuditStubSession([(t, d)])

    monkeypatch.setattr("app.routes.system.Path", _make_missing_path)

    client = _client_with_audit(session)
    resp = client.get("/system/audit-disk")
    body = resp.json()
    assert len(body["discrepancies"]) == 1
    assert body["discrepancies"][0]["kind"] == "missing_on_disk"


def test_audit_disk_reports_no_download_for_exported():
    """Track is `exported` but no Download row — outer-join hands back
    `(Track, None)`."""
    t = _make_track()
    session = _AuditStubSession([(t, None)])
    client = _client_with_audit(session)
    resp = client.get("/system/audit-disk")
    body = resp.json()
    assert body["exported_with_download"] == 0
    assert len(body["discrepancies"]) == 1
    assert body["discrepancies"][0]["kind"] == "no_download_for_exported"


def test_audit_disk_deduplicates_repeat_download_rows(monkeypatch):
    """outer-join may emit `(Track, d1)` and `(Track, d2)` for a track with
    multiple historical downloads. We must only count + scan the track once."""
    t = _make_track()
    d1 = _make_download(t)
    d2 = _make_download(t)
    session = _AuditStubSession([(t, d1), (t, d2)])

    monkeypatch.setattr("app.routes.system.Path", _make_existing_path)
    monkeypatch.setattr(
        "app.routes.system.shutil.disk_usage",
        lambda _p: SimpleNamespace(free=1000, total=2000, used=1000),
    )

    client = _client_with_audit(session)
    resp = client.get("/system/audit-disk")
    body = resp.json()
    # Track counted once.
    assert body["exported_tracks"] == 1
    # Both downloads contributed to the with_download tally — first match wins.
    assert body["exported_with_download"] == 1
    assert body["discrepancies"] == []


# ------------------------------ stats -------------------------------------


def test_stats_marks_workers_alive_or_dead():
    """Workers with a fresh heartbeat key are alive; those without are dead."""
    redis = _FakeRedis(
        {
            "normalization-worker": 80,  # fresh
            "search-worker": 30,         # fresh
            # download-worker missing → dead
        }
    )
    session = _StatsStubSession(status_counts=[], hourly_exports=[])
    client = _client_with_audit(session, redis=redis)

    resp = client.get("/system/stats")
    assert resp.status_code == 200
    body = resp.json()
    by_name = {w["name"]: w for w in body["workers"]}
    assert by_name["normalization-worker"]["alive"] is True
    assert by_name["search-worker"]["alive"] is True
    assert by_name["download-worker"]["alive"] is False
    assert by_name["download-worker"]["last_seen_seconds_ago"] is None


def test_stats_reports_status_histogram_and_throughput():
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    status_counts = [
        (TrackStatus.EXPORTED, 50),
        (TrackStatus.FAILED_REVIEW, 7),
    ]
    hourly_exports = [
        (now, 3),
        (now - timedelta(hours=1), 5),
        (now - timedelta(hours=2), 1),
    ]
    session = _StatsStubSession(status_counts, hourly_exports)
    client = _client_with_audit(session)

    resp = client.get("/system/stats")
    body = resp.json()
    status_by_label = {s["status"]: s["count"] for s in body["status_counts"]}
    assert status_by_label == {"exported": 50, "failed_review": 7}
    assert body["exports_last_24h"] == 9  # 3 + 5 + 1
    # 24 buckets total, oldest first ordering is hour_ago=23 .. 0 in the
    # response payload (we keep newest-first ordering by hour_ago = 0).
    assert len(body["exports_per_hour"]) == 24
    by_offset = {b["hour_ago"]: b["exported"] for b in body["exports_per_hour"]}
    assert by_offset[0] == 3
    assert by_offset[1] == 5
    assert by_offset[2] == 1
    assert by_offset[12] == 0  # gap filled with 0
    # Gear slots (no active slots in fake redis)
    assert body["hot_active"] == 0
    assert body["cold_active"] == 0


# ----------------------------- helpers -----------------------------------


def _make_existing_path(*_args, **_kwargs):
    """Path() factory that always reports `exists()` True and a 1KB stat."""
    return SimpleNamespace(
        exists=lambda: True,
        stat=lambda: SimpleNamespace(st_size=1024),
        rglob=lambda _pat: iter(()),
    )


def _make_missing_path(*_args, **_kwargs):
    """Path() factory that always reports `exists()` False."""
    return SimpleNamespace(
        exists=lambda: False,
        stat=lambda: SimpleNamespace(st_size=0),
        rglob=lambda _pat: iter(()),
    )
