// Thin fetch wrapper around the FastAPI service. The Vite dev server proxies
// /api → :8000; in a future Docker build the same prefix will be served
// behind a reverse proxy. Either way the frontend stays the same.

import type {
  Bucket,
  GearState,
  ReviewActionResult,
  ReviewDetail,
  ReviewList,
  SpotifyIngestRequest,
  SpotifyIngestResponse,
  TrackList,
  TrackSummary,
} from "@/api/types";

// FastAPI emits {"detail": "..."} on HTTPException; surface it so the UI can
// show meaningful errors (e.g. "no spotify tokens; run python -m app.cli...").
export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

async function readDetail(resp: Response): Promise<string> {
  try {
    const body = await resp.json();
    if (typeof body?.detail === "string") return body.detail;
    return JSON.stringify(body);
  } catch {
    return resp.statusText || `HTTP ${resp.status}`;
  }
}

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
    throw new ApiError(resp.status, await readDetail(resp));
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

  ingestSpotify: (playlist: string) =>
    jsonPost<SpotifyIngestResponse>("/ingest/spotify", {
      playlist,
    } satisfies SpotifyIngestRequest),
};

export function trackQueryKey(bucket: Bucket): readonly unknown[] {
  return ["tracks", bucket];
}

export const gearQueryKey = ["system", "gear"] as const;
export const reviewQueryKey = ["review", "list"] as const;
export function reviewDetailQueryKey(id: string): readonly unknown[] {
  return ["review", "detail", id];
}
