"""Shared FastAPI dependencies.

`get_redis` and `get_db_engine` return objects stashed on `app.state` by the
lifespan handler. Tests override these via `app.dependency_overrides` to
substitute fakes — every route module imports them from here so the
overrides resolve correctly.
"""
from __future__ import annotations

from fastapi import Request


def get_redis(request: Request):
    return request.app.state.redis


def get_db_engine(request: Request):
    return request.app.state.db_engine
