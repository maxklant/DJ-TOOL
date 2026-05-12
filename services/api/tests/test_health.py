from app.deps import get_redis
from app.main import app
from tests.conftest import _FakeRedisFail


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
