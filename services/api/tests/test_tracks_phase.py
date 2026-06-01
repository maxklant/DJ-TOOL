"""Tests for GET /tracks/{id}/phase.

The endpoint reads the Redis-backed per-track phase tracker written by
the workers (`shared/worker/phase.py`). Worker integration is tested in
each worker's own suite; this file exercises the read path only.
"""
from __future__ import annotations

from uuid import uuid4

import fakeredis.aioredis
import pytest
from fastapi.testclient import TestClient

from app.deps import get_redis
from app.main import app
from shared.worker.phase import set_track_phase


@pytest.fixture
def fake_redis():
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


@pytest.fixture
def client(fake_redis):
    app.dependency_overrides[get_redis] = lambda: fake_redis
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_get_phase_404_when_no_phase_recorded(client):
    resp = client.get(f"/tracks/{uuid4()}/phase")
    assert resp.status_code == 404


def test_get_phase_returns_recorded_state(client, fake_redis):
    track_id = uuid4()

    import asyncio
    asyncio.run(
        set_track_phase(
            fake_redis, track_id, "worker.hashing", worker="download-worker"
        )
    )

    resp = client.get(f"/tracks/{track_id}/phase")
    assert resp.status_code == 200
    body = resp.json()
    assert body["track_id"] == str(track_id)
    assert body["phase"] == "worker.hashing"
    assert body["worker"] == "download-worker"
    assert body["updated_at"]  # ISO-8601 set by the helper


def test_get_phase_invalid_uuid_returns_422(client):
    resp = client.get("/tracks/not-a-uuid/phase")
    assert resp.status_code == 422
