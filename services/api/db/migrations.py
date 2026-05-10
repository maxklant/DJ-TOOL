"""Programmatic alembic upgrade head, callable from the api-service lifespan.

Alembic uses a sync engine (psycopg2) under the hood; we run the upgrade in a
worker thread so the event loop is never blocked and we never nest asyncio.run.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config

from shared.config import get_settings


# alembic.ini lives at the service root: /app/alembic.ini in container,
# services/api/alembic.ini in the repo. Resolve relative to this file.
SERVICE_ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_INI_PATH = SERVICE_ROOT / "alembic.ini"


def _to_sync_url(url: str) -> str:
    """Alembic env.py uses psycopg2 (sync). asyncpg URLs would deadlock."""
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql+psycopg2://" + url[len("postgresql+asyncpg://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


def _build_config(database_url: str | None = None) -> Config:
    cfg = Config(str(ALEMBIC_INI_PATH))
    # Resolve script_location to an absolute path so the helper is cwd-
    # independent (otherwise tests invoked from outside services/api/ break
    # on the relative `migrations` lookup).
    cfg.set_main_option("script_location", str(SERVICE_ROOT / "migrations"))
    url = database_url or get_settings().postgres_url
    cfg.set_main_option("sqlalchemy.url", _to_sync_url(url))
    return cfg


def upgrade_to_head_sync(database_url: str | None = None) -> None:
    """Synchronous alembic upgrade. Used by tests and by the async wrapper."""
    cfg = _build_config(database_url)
    command.upgrade(cfg, "head")


async def upgrade_to_head() -> None:
    """Async wrapper for use inside the FastAPI lifespan."""
    await asyncio.to_thread(upgrade_to_head_sync)
