#!/usr/bin/env python3
"""Pipeline validation tool.

Reads the live DB and checks every exported track against three rules:
  1. Winner is an Extended Mix
  2. Winner bitrate >= 320 kbps (or FLAC)
  3. Winner filename matches the track's artist (identity check)

Usage (from repo root, Docker stack running):
    docker compose run --rm -e PYTHONPATH=/app \\
        -e DATABASE_URL=postgresql+asyncpg://djuser:djpass@postgres:5432/djdb \\
        scoring-worker python /app/tools/validate_pipeline.py

    Optional flags:
        --limit N       Analyse only the N most-recent exported tracks (default 500)
        --fail-only     Print only failing tracks (default: print all)
        --json          Emit newline-delimited JSON instead of human-readable output
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import defaultdict
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

from shared.queue.events import MixType
from shared.scoring.components import (
    detect_filename_mix_type,
    is_rejected_identity,
    is_rejected_quality,
)

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://djuser:djpass@postgres:5432/djdb",
)


# ---------------------------------------------------------------------------
# Result builder
# ---------------------------------------------------------------------------

def _make_result(
    track_id: str,
    artist: str,
    title: str,
    status: str,
    winner_filename: str | None,
    winner_bitrate: int | None,
    winner_codec: str | None,
    winner_score: int,
    total_candidates: int,
    extended_candidates: int,
) -> dict:
    if winner_filename is None:
        return {
            "track_id": track_id,
            "artist": artist,
            "title": title,
            "status": status,
            "rule_extended": False,
            "rule_quality": False,
            "rule_identity": False,
            "pass": False,
            "failure_reasons": ["no_winner"],
            "winner_filename": None,
            "winner_score": 0,
            "total_candidates": total_candidates,
            "extended_candidates": extended_candidates,
        }

    mix = detect_filename_mix_type(winner_filename)
    rule_extended = mix == MixType.EXTENDED
    rule_quality = not is_rejected_quality(winner_codec, winner_bitrate)
    rule_identity = not is_rejected_identity(artist, winner_filename)

    failures = []
    if not rule_extended:
        failures.append(f"not_extended (detected={mix.value})")
    if not rule_quality:
        failures.append(f"low_quality (bitrate={winner_bitrate}, codec={winner_codec})")
    if not rule_identity:
        failures.append("identity_mismatch (artist not in filename)")

    return {
        "track_id": track_id,
        "artist": artist,
        "title": title,
        "status": status,
        "rule_extended": rule_extended,
        "rule_quality": rule_quality,
        "rule_identity": rule_identity,
        "pass": not failures,
        "failure_reasons": failures,
        "winner_filename": winner_filename.split("\\")[-1].split("/")[-1],
        "winner_score": winner_score,
        "total_candidates": total_candidates,
        "extended_candidates": extended_candidates,
    }


# ---------------------------------------------------------------------------
# DB queries + evaluation
# ---------------------------------------------------------------------------

async def run_validation(limit: int, fail_only: bool, emit_json: bool) -> int:
    """Returns exit code: 0 = all pass, 1 = at least one failure."""
    engine = create_async_engine(DATABASE_URL, echo=False)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        from db.models import Candidate, Download, Track
        from db.enums import TrackStatus

        track_rows = (
            await session.execute(
                select(Track.id, Track.artist, Track.title, Track.status)
                .where(Track.status == TrackStatus.EXPORTED)
                .order_by(Track.created_at.desc())
                .limit(limit)
            )
        ).all()

        if not track_rows:
            print("No exported tracks found.")
            return 0

        track_ids = [r[0] for r in track_rows]

        dl_rows = (
            await session.execute(
                select(Download.track_id, Download.candidate_id, Download.file_path)
                .where(Download.track_id.in_(track_ids))
            )
        ).all()
        download_by_track: dict[UUID, tuple[UUID, str]] = {}
        for track_id, cand_id, file_path in dl_rows:
            download_by_track[track_id] = (cand_id, file_path or "")

        cand_rows = (
            await session.execute(
                select(
                    Candidate.id,
                    Candidate.track_id,
                    Candidate.filename,
                    Candidate.bitrate,
                    Candidate.codec,
                    Candidate.score,
                ).where(Candidate.track_id.in_(track_ids))
            )
        ).all()

        cands_by_track: dict[UUID, list[dict]] = defaultdict(list)
        for cid, tid, fname, bitrate, codec, score in cand_rows:
            cands_by_track[tid].append({
                "id": cid,
                "filename": fname,
                "bitrate": bitrate,
                "codec": codec,
                "score": score,
            })

    await engine.dispose()

    results = []
    for track_id, artist, title, status in track_rows:
        cands = cands_by_track.get(track_id, [])
        extended_count = sum(
            1 for c in cands
            if detect_filename_mix_type(c["filename"]) == MixType.EXTENDED
        )

        dl = download_by_track.get(track_id)
        if dl is None:
            winner_filename = None
            winner_bitrate = None
            winner_codec = None
            winner_score = 0
        else:
            chosen_cand_id, file_path = dl
            chosen = next((c for c in cands if c["id"] == chosen_cand_id), None)
            if chosen is None:
                winner_filename = file_path
                winner_bitrate = None
                winner_codec = None
                winner_score = 0
            else:
                winner_filename = chosen["filename"]
                winner_bitrate = chosen["bitrate"]
                winner_codec = chosen["codec"]
                winner_score = chosen["score"]

        results.append(_make_result(
            track_id=str(track_id),
            artist=artist,
            title=title,
            status=status.value,
            winner_filename=winner_filename,
            winner_bitrate=winner_bitrate,
            winner_codec=winner_codec,
            winner_score=winner_score,
            total_candidates=len(cands),
            extended_candidates=extended_count,
        ))

    failures = [r for r in results if not r["pass"]]
    passes = [r for r in results if r["pass"]]

    if emit_json:
        for r in (failures if fail_only else results):
            print(json.dumps(r))
    else:
        if not fail_only:
            print(f"{'PASS':4s}  {'Artist':<30s}  {'Title':<40s}")
            print("-" * 80)
            for r in passes:
                print(f"{'✓':4s}  {r['artist'][:30]:<30s}  {r['title'][:40]:<40s}")

        if failures:
            print(f"\n{'FAIL':4s}  {'Artist':<30s}  {'Title':<40s}  Reasons")
            print("-" * 100)
            for r in failures:
                reasons = ", ".join(r["failure_reasons"])
                winner = r["winner_filename"] or "(none)"
                print(f"{'✗':4s}  {r['artist'][:30]:<30s}  {r['title'][:40]:<40s}  {reasons}")
                print(f"      winner: {winner[:80]}")

        print(f"\n{'='*60}")
        print(f"Tracks analysed : {len(results)}")
        print(f"PASS            : {len(passes)}")
        print(f"FAIL            : {len(failures)}")
        if failures:
            reason_counts: dict[str, int] = defaultdict(int)
            for r in failures:
                for reason in r["failure_reasons"]:
                    key = reason.split(" ")[0]
                    reason_counts[key] += 1
            print("Failure breakdown:")
            for reason, count in sorted(reason_counts.items(), key=lambda x: -x[1]):
                print(f"  {reason:<30s} {count}")

    return 1 if failures else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="DJ Tool pipeline validation")
    parser.add_argument("--limit", type=int, default=500,
                        help="Max exported tracks to analyse (default 500)")
    parser.add_argument("--fail-only", action="store_true",
                        help="Only print failing tracks")
    parser.add_argument("--json", action="store_true",
                        help="Emit newline-delimited JSON")
    args = parser.parse_args()

    exit_code = asyncio.run(run_validation(
        limit=args.limit,
        fail_only=args.fail_only,
        emit_json=args.json,
    ))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
