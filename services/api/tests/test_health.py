import pytest
from fastapi.testclient import TestClient

from app.main import app, get_pg_pool, get_redis


class _FakeRedisOK:
    async def ping(self):
        return True


class _FakeRedisFail:
    async def ping(self):
        raise RuntimeError("redis offline")


class _FakeConn:
    async def fetchval(self, *_args, **_kwargs):
        return 1


class _FakeAcquireCM:
    async def __aenter__(self):
        return _FakeConn()

    async def __aexit__(self, *_exc):
        return False


class _FakePoolOK:
    def acquire(self):
        return _FakeAcquireCM()


@pytest.fixture
def client():
    app.dependency_overrides[get_redis] = lambda: _FakeRedisOK()
    app.dependency_overrides[get_pg_pool] = lambda: _FakePoolOK()
    # No `with TestClient(app)`: bare TestClient skips lifespan, so the real
    # redis/pg connections never get created during unit tests.
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health_returns_ok_when_deps_healthy(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "redis": "ok", "postgres": "ok"}


def test_health_returns_503_when_redis_down(client):
    app.dependency_overrides[get_redis] = lambda: _FakeRedisFail()
    resp = client.get("/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["redis"] == "fail"
    assert body["postgres"] == "ok"
    assert body["status"] == "degraded"
