"""Test fixtures shared across the spotify-worker suite.

Three layers:

1. Pure-python tests (extractor, checksum, fixtures here have no shape).
2. Mock-Spotify tests: a `FakeSpotifyClient` that mimics the real client's
   surface without httpx round-trips.
3. Ingestion tests that need real Postgres + fakeredis. The Postgres setup
   reuses the same `dj_tool_test` database as services/api/db/tests so we
   only pay the alembic-bootstrap cost once per session.
"""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone
from typing import AsyncIterator, Callable, Optional
from urllib.parse import urlparse, urlunparse
from uuid import uuid4

import fakeredis.aioredis
import psycopg2
import pytest
import pytest_asyncio
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool


# ---------------------------------------------------------------- redis fixture

@pytest_asyncio.fixture
async def redis() -> AsyncIterator[fakeredis.aioredis.FakeRedis]:
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        yield client
    finally:
        try:
            await client.flushall()
        finally:
            await client.aclose()


# ---------------------------------------------------------------- clock fixture

class FakeClock:
    """Manually-advanced UTC clock for deterministic auth/expiry assertions."""

    def __init__(self, start: Optional[datetime] = None) -> None:
        self._t = start or datetime(2026, 5, 10, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self._t

    def advance(self, **kwargs) -> datetime:
        self._t = self._t + timedelta(**kwargs)
        return self._t


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


# ---------------------------------------------------------------- spotify fakes

class FakeSpotifyClient:
    """Minimal Spotify-API stand-in. Implements just the surface the
    ingestion service touches (`get_playlist`, `fetch_all_playlist_tracks`).
    """

    def __init__(
        self,
        *,
        playlist_meta: dict,
        items: list[dict],
        page_size: int = 100,
    ) -> None:
        self.playlist_meta = playlist_meta
        self.items = items
        self.page_size = page_size
        self.calls: list[tuple[str, dict]] = []

    async def get_playlist(self, playlist_id: str) -> dict:
        self.calls.append(("get_playlist", {"playlist_id": playlist_id}))
        return self.playlist_meta

    async def fetch_all_playlist_tracks(
        self,
        playlist_id: str,
        *,
        max_tracks: int,
        page_size: int = 100,
    ) -> list[dict]:
        self.calls.append(
            ("fetch_all_playlist_tracks", {
                "playlist_id": playlist_id,
                "max_tracks": max_tracks,
            })
        )
        if len(self.items) > max_tracks:
            from shared.spotify_ingest.spotify_client import PlaylistTooLarge
            raise PlaylistTooLarge(
                f"fake playlist {playlist_id} has {len(self.items)} > {max_tracks}"
            )
        return list(self.items)


def make_track_item(
    *,
    uri: str,
    title: str,
    artists: list[str],
    duration_ms: int = 240_000,
    isrc: Optional[str] = None,
    is_local: bool = False,
    type_: str = "track",
) -> dict:
    """Build a Spotify-shaped playlist-item dict."""
    track: dict = {
        "uri": uri,
        "name": title,
        "duration_ms": duration_ms,
        "artists": [{"name": n} for n in artists],
        "type": type_,
        "is_local": is_local,
    }
    if isrc is not None:
        track["external_ids"] = {"isrc": isrc}
    return {"track": track, "is_local": is_local}


def make_playlist_meta(
    *,
    spotify_id: str,
    name: str,
    snapshot_id: str,
    total: int,
) -> dict:
    return {
        "id": spotify_id,
        "name": name,
        "snapshot_id": snapshot_id,
        "tracks": {"total": total},
    }


# -------------------------------------------------------------- postgres setup
# Mirrors services/api/db/tests/conftest.py — same test DB, same alembic head.

TEST_DB_NAME = os.environ.get("POSTGRES_TEST_DB", "dj_tool_test")
DEFAULT_ADMIN_URL = os.environ.get(
    "POSTGRES_TEST_ADMIN_URL",
    "postgresql://dj:dj_dev_password@localhost:5432/postgres",
)


def _swap_dbname(url: str, new_db: str) -> str:
    parsed = urlparse(url)
    return urlunparse(parsed._replace(path=f"/{new_db}"))


def _strip_driver(url: str) -> str:
    if url.startswith("postgresql+psycopg2://"):
        return "postgresql://" + url[len("postgresql+psycopg2://"):]
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + url[len("postgresql+asyncpg://"):]
    return url


def _async_url(sync_url: str) -> str:
    if sync_url.startswith("postgresql+asyncpg://"):
        return sync_url
    if sync_url.startswith("postgresql+psycopg2://"):
        return "postgresql+asyncpg://" + sync_url[len("postgresql+psycopg2://"):]
    if sync_url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + sync_url[len("postgresql://"):]
    return sync_url


def _postgres_available() -> bool:
    """Probe the admin DSN. If postgres isn't reachable, ingestion tests skip."""
    try:
        conn = psycopg2.connect(_strip_driver(DEFAULT_ADMIN_URL), connect_timeout=2)
    except Exception:
        return False
    conn.close()
    return True


@pytest.fixture(scope="session")
def test_db_url_sync() -> str:
    return _swap_dbname(_strip_driver(DEFAULT_ADMIN_URL), TEST_DB_NAME)


@pytest.fixture(scope="session")
def test_db_url_async(test_db_url_sync: str) -> str:
    return _async_url(test_db_url_sync)


@pytest.fixture(scope="session")
def _postgres_available_flag() -> bool:
    return _postgres_available()


@pytest.fixture(scope="session", autouse=True)
def _create_and_migrate_test_db(test_db_url_sync: str, _postgres_available_flag: bool):
    """Drop+create the shared test DB and migrate to head. No-op if Postgres
    is unreachable; tests using `db_session` will skip in that case."""
    if not _postgres_available_flag:
        yield
        return
    admin_dsn = _strip_driver(DEFAULT_ADMIN_URL)
    conn = psycopg2.connect(admin_dsn)
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pg_terminate_backend(pid) "
                "FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (TEST_DB_NAME,),
            )
            cur.execute(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}"')
            cur.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    finally:
        conn.close()
    from db.migrations import upgrade_to_head_sync
    upgrade_to_head_sync(database_url=test_db_url_sync)
    yield


@pytest_asyncio.fixture
async def db_session(
    test_db_url_async: str, _postgres_available_flag: bool
) -> AsyncIterator[AsyncSession]:
    """Per-test rolled-back session. Skips when Postgres is unreachable."""
    if not _postgres_available_flag:
        pytest.skip("postgres not reachable; integration tests skipped")
    engine = create_async_engine(test_db_url_async, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            trans = await conn.begin()
            factory = async_sessionmaker(
                bind=conn,
                expire_on_commit=False,
                class_=AsyncSession,
                join_transaction_mode="create_savepoint",
            )
            async_session = factory()
            try:
                yield async_session
            finally:
                await async_session.close()
                if trans.is_active:
                    await trans.rollback()
    finally:
        await engine.dispose()
