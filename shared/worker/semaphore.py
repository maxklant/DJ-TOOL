"""Replaceable async semaphore — shared by download-worker and
validation-worker (Stage 2).

A standard `asyncio.Semaphore` has a fixed cap set at construction time.
`ReplaceableSemaphore` reads the cap fresh on each acquire, so a live gear
change (quiet → turbo) propagates to the *next* transfer without restarting
the worker. Already-held slots keep their hold — the change is forward-only.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import AsyncIterator


class ReplaceableSemaphore:
    """Async semaphore whose cap is re-resolved per-acquire from the caller.

    Usage::

        sem = ReplaceableSemaphore()
        cap = await get_live_cap()          # e.g. read from Redis
        async with sem.slot(cap):
            ...                             # at most `cap` concurrent holders
    """

    def __init__(self) -> None:
        self._in_flight = 0
        self._slot_freed = asyncio.Event()
        self._slot_freed.set()  # initially: a slot is available

    @property
    def in_flight(self) -> int:
        return self._in_flight

    async def acquire(self, cap: int) -> None:
        cap = max(1, cap)
        while True:
            if self._in_flight < cap:
                self._in_flight += 1
                if self._in_flight >= cap:
                    self._slot_freed.clear()
                return
            await self._slot_freed.wait()

    def release(self) -> None:
        if self._in_flight > 0:
            self._in_flight -= 1
        self._slot_freed.set()

    @asynccontextmanager
    async def slot(self, cap: int) -> AsyncIterator[None]:
        await self.acquire(cap)
        try:
            yield
        finally:
            self.release()


__all__ = ["ReplaceableSemaphore"]
