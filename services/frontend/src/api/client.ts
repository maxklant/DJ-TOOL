// Thin fetch wrapper around the FastAPI service. The Vite dev server proxies
// /api → :8000; in a future Docker build the same prefix will be served
// behind a reverse proxy. Either way the frontend stays the same.

import type {
  Bucket,
  ConfigList,
  ConfigValue,
  DiskAuditResult,
  GearState,
  LibraryGenreCount,
  LibraryList,
  LibraryScanStatus,
  SetDetail,
  SetSuggestion,
  SetSummary,
  PlaylistList,
  RekordboxImportResult,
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
  WantedInput,
  WantedItem,
  WantedStatus,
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

async function jsonPatch<T>(path: string, body: unknown): Promise<T> {
  const resp = await fetch(`${BASE}${path}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    throw new ApiError(resp.status, await readDetail(resp));
  }
  return (await resp.json()) as T;
}

async function deleteNoContent(path: string): Promise<void> {
  const resp = await fetch(`${BASE}${path}`, { method: "DELETE" });
  if (!resp.ok) {
    throw new ApiError(resp.status, await readDetail(resp));
  }
}

export interface LibraryQuery extends TrackListExtraFilters {
  q?: string;
  genre?: string;
  limit?: number;
  offset?: number;
}

export const api = {
  listLibrary: (query: LibraryQuery = {}) => {
    const params = new URLSearchParams({
      limit: String(query.limit ?? 100),
      offset: String(query.offset ?? 0),
    });
    if (query.q) params.set("q", query.q);
    if (query.genre) params.set("genre", query.genre);
    if (query.bpmMin != null) params.set("bpm_min", String(query.bpmMin));
    if (query.bpmMax != null) params.set("bpm_max", String(query.bpmMax));
    if (query.camelotKey) params.set("camelot_key", query.camelotKey);
    if (query.durationMinMs != null)
      params.set("duration_min_ms", String(query.durationMinMs));
    if (query.durationMaxMs != null)
      params.set("duration_max_ms", String(query.durationMaxMs));
    if (query.sortBy) params.set("sort_by", query.sortBy);
    if (query.sortDir) params.set("sort_dir", query.sortDir);
    return jsonGet<LibraryList>(`/library?${params.toString()}`);
  },
  listLibraryGenres: () => jsonGet<LibraryGenreCount[]>("/library/genres"),
  getLibraryStatus: () => jsonGet<LibraryScanStatus>("/library/status"),
  requestLibraryScan: () => jsonPost<{ requested: boolean }>("/library/scan"),
  libraryAudioUrl: (id: string) => `${BASE}/library/${id}/audio`,

  // Set builder (Chain 14)
  setRekordboxUrl: (id: string) => `${BASE}/sets/${id}/rekordbox.xml`,
  allSetsRekordboxUrl: () => `${BASE}/sets/export/rekordbox.xml`,
  listSets: () => jsonGet<SetSummary[]>("/sets"),
  createSet: (name: string) => jsonPost<SetDetail>("/sets", { name }),
  getSet: (id: string) => jsonGet<SetDetail>(`/sets/${id}`),
  renameSet: (id: string, name: string) => jsonPatch<SetDetail>(`/sets/${id}`, { name }),
  putSetTracks: (id: string, trackIds: string[]) =>
    jsonPut<SetDetail, { track_ids: string[] }>(`/sets/${id}/tracks`, { track_ids: trackIds }),
  deleteSet: (id: string) => deleteNoContent(`/sets/${id}`),
  getSetSuggestions: (id: string, opts: { genre?: string; tolerancePct?: number } = {}) => {
    const params = new URLSearchParams({ limit: "20" });
    if (opts.genre) params.set("genre", opts.genre);
    if (opts.tolerancePct) params.set("tolerance_pct", String(opts.tolerancePct));
    return jsonGet<SetSuggestion[]>(`/sets/${id}/suggestions?${params.toString()}`);
  },

  // Rekordbox playlist import (Chain 17): the exported XML goes up as-is.
  importRekordbox: async (file: Blob, addMissingToWanted: boolean): Promise<RekordboxImportResult> => {
    const params = new URLSearchParams();
    if (addMissingToWanted) params.set("add_missing_to_wanted", "true");
    const resp = await fetch(`${BASE}/sets/import/rekordbox?${params.toString()}`, {
      method: "POST",
      headers: { "Content-Type": "application/xml" },
      body: file,
    });
    if (!resp.ok) {
      throw new ApiError(resp.status, await readDetail(resp));
    }
    return (await resp.json()) as RekordboxImportResult;
  },

  // Wanted list (Chain 16)
  listWanted: () => jsonGet<WantedItem[]>("/wanted"),
  addWanted: (body: WantedInput) => jsonPost<WantedItem>("/wanted", body),
  patchWanted: (id: string, body: Partial<WantedInput> & { status?: WantedStatus }) =>
    jsonPatch<WantedItem>(`/wanted/${id}`, body),
  deleteWanted: (id: string) => deleteNoContent(`/wanted/${id}`),
  importFailedWanted: () => jsonPost<{ added: number; found: number }>("/wanted/import-failed"),
  matchWanted: () => jsonPost<{ found: number }>("/wanted/match"),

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

export const libraryQueryKey = ["library", "list"] as const;
export const libraryGenresQueryKey = ["library", "genres"] as const;
export const libraryStatusQueryKey = ["library", "status"] as const;

export const setsQueryKey = ["sets", "list"] as const;
export const setQueryKey = (id: string) => ["sets", "detail", id] as const;
export const setSuggestionsQueryKey = (id: string) => ["sets", "suggestions", id] as const;

export const wantedQueryKey = ["wanted", "list"] as const;
