// Thin fetch wrapper around the FastAPI service. The Vite dev server proxies
// /api → :8000; in a future Docker build the same prefix will be served
// behind a reverse proxy. Either way the frontend stays the same.

import type {
  Bucket,
  ConfigList,
  ConfigValue,
  DiskAuditResult,
  GearState,
  PlaylistList,
  PlaylistSummary,
  ReviewActionResult,
  ReviewDetail,
  ReviewList,
  RetryAllResult,
  RetryResult,
  SpotifyIngestRequest,
  SpotifyIngestResponse,
  StatsResult,
  TrackDetail,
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

export type TrackSortBy =
  | "added"
  | "bpm"
  | "key"
  | "duration"
  | "artist"
  | "title";
export type TrackSortDir = "asc" | "desc";

export interface TrackListExtraFilters {
  bpmMin?: number | null;
  bpmMax?: number | null;
  camelotKey?: string | null;
  durationMinMs?: number | null;
  durationMaxMs?: number | null;
  sortBy?: TrackSortBy | null;
  sortDir?: TrackSortDir | null;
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

async function jsonDelete<T>(path: string): Promise<T> {
  const resp = await fetch(`${BASE}${path}`, { method: "DELETE" });
  if (!resp.ok) {
    throw new ApiError(resp.status, await readDetail(resp));
  }
  return (await resp.json()) as T;
}

export const api = {
  listTracks: (
    bucket: Bucket,
    limit = 50,
    playlistId?: string,
    q?: string,
    extra: TrackListExtraFilters = {},
  ) => {
    const params = new URLSearchParams({
      bucket,
      limit: String(limit),
    });
    if (playlistId) params.set("playlist_id", playlistId);
    if (q) params.set("q", q);
    if (extra.bpmMin != null) params.set("bpm_min", String(extra.bpmMin));
    if (extra.bpmMax != null) params.set("bpm_max", String(extra.bpmMax));
    if (extra.camelotKey) params.set("camelot_key", extra.camelotKey);
    if (extra.durationMinMs != null)
      params.set("duration_min_ms", String(extra.durationMinMs));
    if (extra.durationMaxMs != null)
      params.set("duration_max_ms", String(extra.durationMaxMs));
    if (extra.sortBy) params.set("sort_by", extra.sortBy);
    if (extra.sortDir) params.set("sort_dir", extra.sortDir);
    return jsonGet<TrackList>(`/tracks?${params.toString()}`);
  },
  listPlaylists: () => jsonGet<PlaylistList>("/playlists"),
  getPlaylist: (id: string) => jsonGet<PlaylistSummary>(`/playlists/${id}`),
  getTrack: (id: string) => jsonGet<TrackSummary>(`/tracks/${id}`),
  getTrackDetail: (id: string) => jsonGet<TrackDetail>(`/tracks/${id}/detail`),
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

  retryTrack: (id: string) => jsonPost<RetryResult>(`/tracks/${id}/retry`),
  retryAllFailed: (playlistId?: string) => {
    const params = new URLSearchParams();
    if (playlistId) params.set("playlist_id", playlistId);
    const qs = params.toString();
    return jsonPost<RetryAllResult>(`/tracks/retry-failed${qs ? `?${qs}` : ""}`);
  },

  getStats: () => jsonGet<StatsResult>("/system/stats"),
  auditDisk: () => jsonGet<DiskAuditResult>("/system/audit-disk"),

  getConfig: () => jsonGet<ConfigList>("/system/config"),
  setConfig: (key: string, value: number) =>
    jsonPut<ConfigValue, { value: number }>(`/system/config/${key}`, { value }),
  resetConfig: (key: string) => jsonDelete<ConfigValue>(`/system/config/${key}`),
};

export function trackQueryKey(bucket: Bucket): readonly unknown[] {
  return ["tracks", bucket];
}

export const gearQueryKey = ["system", "gear"] as const;
export const reviewQueryKey = ["review", "list"] as const;
export function reviewDetailQueryKey(id: string): readonly unknown[] {
  return ["review", "detail", id];
}

export const playlistsQueryKey = ["playlists", "list"] as const;
export function playlistQueryKey(id: string): readonly unknown[] {
  return ["playlists", "detail", id];
}

export function trackDetailQueryKey(id: string): readonly unknown[] {
  return ["tracks", "detail", id];
}

export const statsQueryKey = ["system", "stats"] as const;
export const auditDiskQueryKey = ["system", "audit-disk"] as const;
export const configQueryKey = ["system", "config"] as const;
