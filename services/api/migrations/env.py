"""Alembic environment.

Sync driver (psycopg2) on purpose: alembic.command.upgrade() is sync, and
nesting an async engine inside the FastAPI lifespan deadlocks. The api-service
runs migrations via `await asyncio.to_thread(...)` so the loop stays free.
"""
from __future__ import annotations

import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# Make `db.*` and `shared.*` importable when alembic runs from any cwd.
SERVICE_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = SERVICE_ROOT.parent.parent
for path in (str(SERVICE_ROOT), str(REPO_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from db.models import Base  # noqa: E402
from shared.config import get_settings  # noqa: E402


config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)


def _resolve_url() -> str:
    """Prefer the URL set by the caller (e.g. db.migrations._build_config or
    pytest fixture); fall back to settings for `alembic` CLI invocations."""
    url = config.get_main_option("sqlalchemy.url")
    if url:
        return url
    raw = get_settings().postgres_url
    if raw.startswith("postgresql+asyncpg://"):
        return "postgresql+psycopg2://" + raw[len("postgresql+asyncpg://"):]
    if raw.startswith("postgresql://"):
        return "postgresql+psycopg2://" + raw[len("postgresql://"):]
    return raw


target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=_resolve_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {}) or {}
    section["sqlalchemy.url"] = _resolve_url()
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
