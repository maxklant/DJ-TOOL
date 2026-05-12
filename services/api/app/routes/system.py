"""System endpoints. GET/PUT /system/gear toggles the global concurrency lever.

The dashboard's gear selector calls PUT /system/gear with `{"gear": "..."}`.
Workers re-read `system:gear` on every tick via `shared.queue.GearLever`, so a
gear change takes effect within seconds without restarting anything.
"""
from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.deps import get_redis
from shared.queue.gear import DEFAULT_GEAR, GEAR_CAPS, GearLever

logger = logging.getLogger("app.routes.system")

router = APIRouter(prefix="/system", tags=["system"])

Gear = Literal["quiet", "normal", "turbo"]


class GearState(BaseModel):
    gear: Gear
    caps: dict[str, dict[str, int]] = Field(
        default_factory=lambda: GEAR_CAPS,
        description="Per-gear lane caps, for the dashboard tooltip.",
    )


class GearUpdate(BaseModel):
    gear: Gear


@router.get("/gear", response_model=GearState)
async def read_gear(redis=Depends(get_redis)) -> GearState:
    lever = GearLever(redis)
    current = await lever.get_gear()
    return GearState(gear=current)


@router.put("/gear", response_model=GearState)
async def write_gear(
    update: GearUpdate, redis=Depends(get_redis)
) -> GearState:
    if update.gear not in GEAR_CAPS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"unknown gear: {update.gear}",
        )
    lever = GearLever(redis)
    await lever.set_gear(update.gear)
    logger.info("gear_updated", extra={"gear": update.gear})
    return GearState(gear=update.gear)
