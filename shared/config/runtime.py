"""Runtime-editable settings.

The values here are tunables every operator legitimately wants to twist
without restarting containers. They're stored as overrides in a single
Redis hash (`system:config`); workers read on each tick and fall back to
the compiled-in defaults when no override is present.

This is intentionally a tiny module — the goal is to make a handful of
threshold settings editable from the UI without growing a full
configuration-management layer.

What lives here vs. what doesn't
--------------------------------
* HERE: behavioral tunables that can flip at any time (G_auto, S_min,
  S_reject, MIN_MP3_BITRATE, stuck-download threshold).
* NOT HERE: paths, credentials, secrets — those stay in `.env` /
  shared/config/settings.py and require a container restart by design.

Why a hash and not individual keys
----------------------------------
A single HGETALL is one round-trip regardless of how many settings we
expose, and the read sits on the hot path of every scoring decision. The
Redis hash is the canonical override store; the dict you get back from
`load_overrides()` is a frozen snapshot, never the live hash.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Final, Literal, Optional

from redis.asyncio import Redis

logger = logging.getLogger("shared.config.runtime")


# Single Redis hash holding the live overrides. Each field is a setting key
# from `SETTINGS` below; the value is the serialised override (int/float as
# a string). Missing field == use the default.
CONFIG_KEY: Final[str] = "system:config"


SettingKind = Literal["int", "float"]


@dataclass(frozen=True)
class Setting:
    """One editable knob.

    `default` mirrors the compiled-in value so the UI can show "X (default
    Y)" and offer a one-click reset. `kind` decides whether we cast the
    override to int or float. `min_value` / `max_value` bound the UI input
    AND the PUT endpoint's validation (so a typo can't silently brick a
    worker).
    """

    key: str
    kind: SettingKind
    default: float
    min_value: float
    max_value: float
    label: str
    description: str
    unit: str = ""

    def cast(self, raw: Any) -> float | int:
        if self.kind == "int":
            return int(round(float(raw)))
        return float(raw)


# Registry of editable settings. Adding here automatically exposes a row
# in the UI Settings panel and a key in /system/config — no per-setting
# wiring required. The defaults below mirror DOMAIN_RULES.md (rev 3).
SETTINGS: Final[dict[str, Setting]] = {
    "G_AUTO": Setting(
        key="G_AUTO",
        kind="int",
        default=25,
        min_value=0,
        max_value=100,
        label="Auto-approve gap",
        description=(
            "Confidence gap between the top scored candidate and the runner-up. "
            "When the gap meets or exceeds this value, the track is routed to "
            "auto-download. Lower = more auto-approvals, more risk."
        ),
    ),
    "S_MIN": Setting(
        key="S_MIN",
        kind="int",
        default=60,
        min_value=0,
        max_value=200,
        label="Minimum top score (S_min)",
        description=(
            "If the top candidate's absolute score is below this, the track "
            "is sent to review instead of being eligible for auto-download."
        ),
    ),
    "S_REJECT": Setting(
        key="S_REJECT",
        kind="int",
        default=30,
        min_value=0,
        max_value=200,
        label="Hard reject score (S_reject)",
        description=(
            "If the top candidate's absolute score is below this, the track "
            "is rejected outright (no review queue entry)."
        ),
    ),
    "MIN_MP3_BITRATE_KBPS": Setting(
        key="MIN_MP3_BITRATE_KBPS",
        kind="int",
        default=320,
        min_value=128,
        max_value=320,
        label="Minimum MP3 bitrate",
        description=(
            "MP3 candidates below this bitrate fail validation. FLAC is "
            "always allowed. Default 320 = DJ-grade only."
        ),
        unit="kbps",
    ),
    "STUCK_THRESHOLD_MINUTES": Setting(
        key="STUCK_THRESHOLD_MINUTES",
        kind="int",
        default=30,
        min_value=5,
        max_value=240,
        label="Stuck-download threshold",
        description=(
            "How long a track may sit in DOWNLOADING with no Redis phase "
            "update before the watchdog resets it and re-runs the pipeline."
        ),
        unit="min",
    ),
}


async def load_overrides(redis: Redis) -> dict[str, float | int]:
    """Return the current override values keyed by setting key.

    Missing keys mean "no override, use default" — the caller resolves
    with `get(redis, key)` if they want the effective value.
    """
    raw = await redis.hgetall(CONFIG_KEY)
    if not raw:
        return {}
    out: dict[str, float | int] = {}
    for k, v in raw.items():
        key = k.decode() if isinstance(k, bytes) else k
        val = v.decode() if isinstance(v, bytes) else v
        setting = SETTINGS.get(key)
        if setting is None:
            # Drop unknown keys — could be a leftover from a deleted setting.
            continue
        try:
            out[key] = setting.cast(val)
        except (TypeError, ValueError):
            logger.warning(
                "runtime_config_unparseable",
                extra={"key": key, "value": val},
            )
    return out


async def get(redis: Redis, key: str) -> float | int:
    """Effective value: override if present, else compiled-in default."""
    setting = SETTINGS[key]  # KeyError = programmer bug, surface it
    raw = await redis.hget(CONFIG_KEY, key)
    if raw is None:
        return setting.cast(setting.default)
    try:
        return setting.cast(raw)
    except (TypeError, ValueError):
        return setting.cast(setting.default)


async def set_value(redis: Redis, key: str, value: Any) -> float | int:
    """Validate + store an override. Returns the value as stored.

    Raises ValueError on out-of-range or non-castable input — the API
    surfaces that as 400.
    """
    setting = SETTINGS.get(key)
    if setting is None:
        raise ValueError(f"unknown setting: {key}")
    try:
        cast = setting.cast(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"could not cast {value!r} to {setting.kind}") from exc
    if cast < setting.min_value or cast > setting.max_value:
        raise ValueError(
            f"{key}={cast} outside allowed range "
            f"[{setting.min_value}, {setting.max_value}]"
        )
    await redis.hset(CONFIG_KEY, key, str(cast))
    return cast


async def reset(redis: Redis, key: str) -> None:
    """Remove an override so the setting falls back to its default."""
    if key not in SETTINGS:
        raise ValueError(f"unknown setting: {key}")
    await redis.hdel(CONFIG_KEY, key)


__all__ = [
    "CONFIG_KEY",
    "SETTINGS",
    "Setting",
    "SettingKind",
    "get",
    "load_overrides",
    "reset",
    "set_value",
]
