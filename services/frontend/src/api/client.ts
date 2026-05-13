// Thin fetch wrapper around the FastAPI service. The Vite dev server proxies
// /api → :8000; in a future Docker build the same prefix will be served
// behind a reverse proxy. Either way the frontend stays the same.

import type {
  Bucket,
  GearState,
  ReviewActionResult,
  ReviewDetail,
  ReviewList,
  TrackList,
  TrackSummary,
} from "@/api/types";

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

async function jsonPost<T>(path: string, body: unknown = {}): Promise<T> {
  const resp = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    throw new Error(`POST ${path} -> ${resp.status}`);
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
  spectrogramUrl: (id: string) => `${BASE}/tracks/${id}/spectrogram`,
  audioUrl: (id: string) => `${BASE}/tracks/${id}/audio`,

  listReview: (limit = 50) => jsonGet<ReviewList>(`/review?limit=${limit}`),
  getReview: (id: string) => jsonGet<ReviewDetail>(`/review/${id}`),
  approveReview: (id: string) =>
    jsonPost<ReviewActionResult>(`/review/${id}/approve`),
  rejectReview: (id: string) =>
    jsonPost<ReviewActionResult>(`/review/${id}/reject`),
  archiveReview: (id: string) =>
    jsonPost<ReviewActionResult>(`/review/${id}/archive`),
};

export function trackQueryKey(bucket: Bucket): readonly unknown[] {
  return ["tracks", bucket];
}

export const gearQueryKey = ["system", "gear"] as const;
export const reviewQueryKey = ["review", "list"] as const;
export function reviewDetailQueryKey(id: string): readonly unknown[] {
  return ["review", "detail", id];
}
