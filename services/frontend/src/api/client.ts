// Thin fetch wrapper around the FastAPI service. The Vite dev server proxies
// /api → :8000; in a future Docker build the same prefix will be served
// behind a reverse proxy. Either way the frontend stays the same.

import type { Bucket, GearState, TrackList, TrackSummary } from "@/api/types";

const BASE = "/api";

async function jsonGet<T>(path: string): Promise<T> {
  const resp = await fetch(`${BASE}${path}`);
  if (!resp.ok) {
    throw new Error(`GET ${path} -> ${resp.status}`);
  }
  return (await resp.json()) as T;
}

async function jsonPut<T, B>(path: string, body: B): Promise<T> {
  const resp = await fetch(`${BASE}${path}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    throw new Error(`PUT ${path} -> ${resp.status}`);
  }
  return (await resp.json()) as T;
}

export const api = {
  listTracks: (bucket: Bucket, limit = 50) =>
    jsonGet<TrackList>(`/tracks?bucket=${bucket}&limit=${limit}`),
  getTrack: (id: string) => jsonGet<TrackSummary>(`/tracks/${id}`),
  getGear: () => jsonGet<GearState>("/system/gear"),
  setGear: (gear: GearState["gear"]) =>
    jsonPut<GearState, { gear: GearState["gear"] }>("/system/gear", { gear }),
  waveformUrl: (id: string) => `${BASE}/tracks/${id}/waveform`,
};

export function trackQueryKey(bucket: Bucket): readonly unknown[] {
  return ["tracks", bucket];
}

export const gearQueryKey = ["system", "gear"] as const;
