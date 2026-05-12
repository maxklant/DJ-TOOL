"""Tests for /system/gear endpoint.

The endpoint reads/writes via `shared.queue.GearLever`, which talks to the
Redis client behind the FastAPI dependency. A `fakeredis.aioredis.FakeRedis`
satisfies the contract exactly — no real Redis required.
"""
import fakeredis.aioredis
import pytest
from fastapi.testclient import TestClient

from app.deps import get_redis
from app.main import app


@pytest.fixture
def fake_redis():
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


@pytest.fixture
def client(fake_redis):
    app.dependency_overrides[get_redis] = lambda: fake_redis
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_get_gear_returns_default_when_unset(client):
    resp = client.get("/system/gear")
    assert resp.status_code == 200
    body = resp.json()
    assert body["gear"] == "normal"
    assert set(body["caps"].keys()) == {"quiet", "normal", "turbo"}


def test_put_gear_persists_and_get_reads_it_back(client):
    put_resp = client.put("/system/gear", json={"gear": "turbo"})
    assert put_resp.status_code == 200
    assert put_resp.json()["gear"] == "turbo"

    get_resp = client.get("/system/gear")
    assert get_resp.status_code == 200
    assert get_resp.json()["gear"] == "turbo"


def test_put_gear_rejects_unknown_value(client):
    resp = client.put("/system/gear", json={"gear": "ludicrous"})
    # pydantic Literal validation hits before our 400 branch
    assert resp.status_code == 422
