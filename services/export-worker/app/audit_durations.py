"""Audit: list every exported file's actual duration vs Spotify's reported
duration. Helps verify the library actually contains Extended Mixes (not
radio edits that happened to match the bare query)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

from mutagen import File as MutagenFile
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

EXPORT_ROOT = Path(os.environ.get("EXPORT_PATH", "/export"))


def audio_duration_s(path: Path) -> float | None:
    try:
        m = MutagenFile(path)
        if m is None or m.info is None:
            return None
        return float(m.info.length)
    except Exception:
        return None


async def main() -> int:
    eng = create_async_engine(
        "postgresql+asyncpg://dj:dj_dev_password@postgres:5432/dj_tool"
    )
    async with eng.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT p.name AS playlist, t.artist, t.title, t.duration_ms "
            "FROM tracks t JOIN playlists p ON p.id = t.playlist_id "
            "WHERE p.spotify_id = ANY(:ids) AND t.status = 'exported'"
        ), {"ids": ["3fOqpCWelycwqujrmZBxc6", "6aWHZIrDq7uKTYlgHivtws"]})).fetchall()
    await eng.dispose()

    # Build a track-name → folder lookup
    by_playlist: dict[str, list[tuple[str, str, int]]] = {}
    for pl, art, ti, dur in rows:
        by_playlist.setdefault(pl, []).append((art, ti, dur))

    import re
    illegal = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
    trailing = re.compile(r'[. ]+$')

    def safe(s: str) -> str:
        c = illegal.sub("_", s)
        c = re.sub(r"\s+", " ", c).strip()
        c = trailing.sub("", c)
        return c[:200] if c else "_"

    print(f"{'playlist':<14} {'track':<60} {'spotify':>9} {'file':>9} {'ratio':>7} verdict")
    print("-" * 110)
    for playlist, tracks in by_playlist.items():
        folder = EXPORT_ROOT / safe(playlist)
        for art, ti, sp_ms in sorted(tracks):
            sa = safe(art)
            st = safe(ti)
            candidates = list(folder.glob(f"{sa} - {st}.*"))
            if not candidates:
                print(f"{playlist:<14} {(art + ' - ' + ti)[:60]:<60} {sp_ms/1000:>8.1f}s  MISSING")
                continue
            f = candidates[0]
            dur = audio_duration_s(f)
            if dur is None:
                continue
            sp_s = sp_ms / 1000
            ratio = dur / sp_s if sp_s > 0 else 0
            if ratio >= 1.4:
                verdict = "EXTENDED ✓"
            elif ratio >= 0.95:
                verdict = "same length"
            else:
                verdict = "shorter (?)"
            label = (art + " - " + ti)[:60]
            print(f"{playlist:<14} {label:<60} {sp_s:>8.1f}s {dur:>8.1f}s {ratio:>6.2f}× {verdict}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
