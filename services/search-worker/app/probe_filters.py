"""One-shot diagnostic: probe slskd with sample queries and report how
many responses/files would be dropped by the new peer-health + extension
filters. Used to tune the thresholds in production.
"""
from __future__ import annotations

import asyncio
import os
import sys

import httpx

KEY = os.environ.get("SLSKD_API_KEY", "")
BASE = os.environ.get("SLSKD_HOST", "http://slskd:5030")


async def probe(client: httpx.AsyncClient, q: str) -> list[dict]:
    for attempt in range(5):
        r = await client.post(
            f"{BASE}/api/v0/searches",
            headers={"X-API-Key": KEY},
            json={"searchText": q, "fileLimit": 100, "responseLimit": 50},
        )
        if r.status_code == 429:
            await asyncio.sleep(3 * (attempt + 1))
            continue
        if r.status_code >= 400:
            print(f"  ! POST failed status={r.status_code} body={r.text[:200]}")
            return []
        break
    try:
        body = r.json()
        sid = body["id"] if isinstance(body, dict) else None
    except Exception:
        print(f"  ! POST parse failed body={r.text[:200]}")
        return []
    if sid is None:
        return []
    await asyncio.sleep(25)
    try:
        rr = await client.get(
            f"{BASE}/api/v0/searches/{sid}/responses",
            headers={"X-API-Key": KEY},
        )
        responses = rr.json() if rr.status_code == 200 else []
        if not isinstance(responses, list):
            responses = []
    finally:
        await client.delete(
            f"{BASE}/api/v0/searches/{sid}", headers={"X-API-Key": KEY}
        )
    return responses


async def main(queries: list[str]) -> int:
    async with httpx.AsyncClient(timeout=60) as c:
        for q in queries:
            resp = await probe(c, q)
            slot_dist: dict[str, int] = {}
            queue_dist = {"short": 0, "long": 0, "unknown": 0}
            speed_dist = {"fast": 0, "slow": 0, "zero": 0, "unknown": 0}
            ext_drop = 0
            ext_kept = 0
            dropped_by_peer = 0
            kept_by_peer = 0
            for r in resp:
                slot = r.get("hasFreeUploadSlot")
                ql = r.get("queueLength")
                us = r.get("uploadSpeed")
                slot_dist[str(slot)] = slot_dist.get(str(slot), 0) + 1
                if ql is None:
                    queue_dist["unknown"] += 1
                elif ql > 50:
                    queue_dist["long"] += 1
                else:
                    queue_dist["short"] += 1
                if us is None:
                    speed_dist["unknown"] += 1
                elif us == 0:
                    speed_dist["zero"] += 1
                elif us > 100000:
                    speed_dist["fast"] += 1
                else:
                    speed_dist["slow"] += 1
                if slot is True:
                    kept_by_peer += 1
                elif slot is False and (ql or 0) > 50:
                    dropped_by_peer += 1
                else:
                    kept_by_peer += 1
                for f in r.get("files", []) or []:
                    fn = f.get("filename", "").lower()
                    if fn.endswith((".flac", ".mp3", ".wav")):
                        ext_kept += 1
                    else:
                        ext_drop += 1
            print(f'--- "{q}" ---')
            print(f"  {len(resp)} responses")
            print(f"  hasFreeUploadSlot dist: {slot_dist}")
            print(f"  queueLength dist: {queue_dist}")
            print(f"  uploadSpeed dist: {speed_dist}")
            print(f"  files: kept={ext_kept} dropped_by_ext={ext_drop}")
            print(
                f"  responses: kept_by_peer={kept_by_peer} "
                f"dropped_by_peer={dropped_by_peer}"
            )
            print()
    return 0


if __name__ == "__main__":
    queries = sys.argv[1:] or [
        "ben hemsley through 2 you",
        "korky buchek keepin on",
        "marclassic you hear me",
    ]
    sys.exit(asyncio.run(main(queries)))
