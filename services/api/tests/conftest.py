import os

# Dummy URLs so importing app.main -> shared.config doesn't require a real .env.
# Tests override the redis/db dependencies before any /health call, so the real
# engine/redis are never touched.
os.environ.setdefault("POSTGRES_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")

import pytest
from fastapi.testclient import TestClient

from app.deps import get_db_engine, get_redis
from app.main import app


class _FakeRedisOK:
    async def ping(self):
        return True


class _FakeRedisFail:
    async def ping(self):
        raise RuntimeError("redis offline")


class _FakeConn:
    async def execute(self, *_args, **_kwargs):
        return None


class _FakeConnectCM:
    async def __aenter__(self):
        return _FakeConn()

    async def __aexit__(self, *_exc):
        return False


class _FakeEngineOK:
    def connect(self):
        return _FakeConnectCM()


@pytest.fixture
def client():
    app.dependency_overrides[get_redis] = lambda: _FakeRedisOK()
    app.dependency_overrides[get_db_engine] = lambda: _FakeEngineOK()
    # No `with TestClient(app)`: bare TestClient skips lifespan, so the real
    # engine/redis connections are never created during /health unit tests.
    yield TestClient(app)
    app.dependency_overrides.clear()
