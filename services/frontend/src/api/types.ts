// Wire types mirroring services/api/app/routes/*. Kept hand-rolled (rather
// than generated from OpenAPI) so a backend rename is a TypeScript compile
// error here, not a silent runtime mismatch.

export type Bucket = "pending" | "in_progress" | "review" | "failed" | "done";

export const BUCKETS: readonly Bucket[] = [
  "pending",
  "in_progress",
  "review",
  "failed",
  "done",
] as const;

export const BUCKET_LABELS: Record<Bucket, string> = {
  pending: "Pending",
  in_progress: "In progress",
  review: "Review",
  failed: "Failed",
  done: "Done",
};

export type Gear = "quiet" | "normal" | "turbo";

export const GEAR_VALUES: readonly Gear[] = ["quiet", "normal", "turbo"] as const;

export interface PlaylistBucketCounts {
  pending: number;
  in_progress: number;
  review: number;
  failed: number;
  done: number;
  total: number;
}

export interface PlaylistSummary {
  id: string;
  spotify_id: string;
  name: string;
  imported_at: string;
  updated_at: string;
  counts: PlaylistBucketCounts;
}

export interface PlaylistList {
  total: number;
  items: PlaylistSummary[];
}

export interface TrackSummary {
  id: string;
  artist: string;
  title: string;
  status: string;
  duration_ms: number;
  created_at: string;
  bucket: Bucket;
  review_reason: string | null;
  bpm: number | null;
  camelot_key: string | null;
  playlist_id: string | null;
}

export interface CandidateDetail {
  id: string;
  uploader: string;
  filename: string;
  codec: string | null;
  bitrate: number | null;
  size: number | null;
  score: number;
  confidence: number;
  source: string;
}

export interface DownloadDetail {
  id: string;
  candidate_id: string;
  file_path: string;
  hash_sha256: string | null;
  filesize: number | null;
  status: string | null;
  downloaded_at: string | null;
  file_exists: boolean;
  file_size_on_disk: number | null;
}

export interface RetryLogDetail {
  id: string;
  stage: string;
  attempt: number;
  reason: string;
  failed_at: string;
  next_attempt_at: string | null;
}

export interface TrackPhaseInline {
  phase: string | null;
  updated_at: string | null;
  worker: string | null;
}

export interface TrackDetail extends TrackSummary {
  playlist_name: string | null;
  spotify_uri: string;
  isrc: string | null;
  candidates: CandidateDetail[];
  downloads: DownloadDetail[];
  retry_log: RetryLogDetail[];
  phase: TrackPhaseInline;
}

export interface TrackList {
  bucket: Bucket;
  total: number;
  items: TrackSummary[];
}

export interface GearState {
  gear: Gear;
  caps: Record<Gear, { hot: number; cold: number }>;
}

export interface WsFrame {
  event_type: string;
  lane: "hot" | "cold" | null;
  event_id: string | null;
  data: Record<string, unknown>;
}

// Review queue — Chain 11.

export interface ReviewCandidate {
  id: string;
  uploader: string;
  filename: string;
  bitrate: number | null;
  codec: string | null;
  score: number;
  confidence: number;
}

export interface ReviewItem {
  review_id: string;
  track_id: string;
  artist: string;
  title: string;
  duration_ms: number;
  mix_type: string;
  reason: string;
  status: string;
  queued_at: string;
  score: number;
  candidate: ReviewCandidate;
}

export interface ReviewList {
  total: number;
  items: ReviewItem[];
}

export interface ReviewDetail extends ReviewItem {
  alternates: ReviewCandidate[];
}

export interface ReviewActionResult {
  review_id: string;
  decision: "approved" | "rejected" | "archived";
  next_review_id: string | null;
  track_status: string;
}

export type View =
  | "home"
  | "library"
  | "playlist"
  | "review"
  | "review-detail"
  | "track-detail"
  | "settings"
  | "logs"
  | "stats"
  | "collection"
  | "sets"
  | "wanted";

// Ingest — POST /ingest/spotify.

export interface SpotifyIngestRequest {
  playlist: string;
}

export interface SpotifyIngestResponse {
  playlist_id: string;
  spotify_id: string;
  name: string;
  track_count: number;
  new_track_count: number;
  snapshot_changed: boolean;
  emitted_events: number;
}

export interface RetryResult {
  track_id: string;
  previous_status: string;
  event_id: string;
}

export interface RetryAllResult {
  retried: number;
  skipped: number;
}

export interface WorkerHealth {
  name: string;
  alive: boolean;
  last_seen_seconds_ago: number | null;
}

export interface StatusCount {
  status: string;
  count: number;
}

export interface ThroughputBucket {
  hour_ago: number;
  exported: number;
}

export interface StatsResult {
  workers: WorkerHealth[];
  status_counts: StatusCount[];
  exports_last_24h: number;
  exports_per_hour: ThroughputBucket[];
  hot_active: number;
  cold_active: number;
}

export interface DiskAuditDiscrepancy {
  track_id: string;
  artist: string;
  title: string;
  status: string;
  file_path: string | null;
  kind: "missing_on_disk" | "no_download_for_exported" | "orphan_db_row";
}

export interface DiskAuditResult {
  exported_tracks: number;
  exported_with_download: number;
  files_on_disk: number;
  discrepancies: DiskAuditDiscrepancy[];
  library_disk_free_bytes: number | null;
  library_disk_total_bytes: number | null;
}

export interface ConfigValue {
  key: string;
  label: string;
  description: string;
  unit: string;
  kind: "int" | "float";
  default: number;
  min_value: number;
  max_value: number;
  value: number;
  is_overridden: boolean;
}

export interface ConfigList {
  items: ConfigValue[];
}

// NAS library (Chain 12) — GET /library, /library/genres, /library/status.

export interface LibraryTrack {
  id: string;
  rel_path: string;
  artist: string;
  title: string;
  genre: string | null;
  folder_genre: string | null;
  bpm: number | null;
  camelot_key: string | null;
  /** "tag" = from the file, "analysis" = measured by library-analyzer (Chain 13). */
  key_source: "tag" | "analysis" | null;
  duration_ms: number | null;
  codec: string;
  bitrate_kbps: number | null;
  first_seen_at: string | null;
  missing: boolean;
}

export interface LibraryList {
  total: number;
  items: LibraryTrack[];
}

export interface LibraryGenreCount {
  genre: string;
  count: number;
}

export interface LibraryScanStatus {
  state: string;
  started_at: string | null;
  finished_at: string | null;
  files: number | null;
  changed: number | null;
  missing: number | null;
  message: string | null;
  total_tracks: number;
  key_from_tag: number;
  key_from_analysis: number;
  key_todo: number;
  key_failed: number;
}

// Set builder (Chain 14) — /sets.

export interface SetSummary {
  id: string;
  name: string;
  track_count: number;
  duration_ms: number;
  updated_at: string;
  source?: "manual" | "rekordbox";
}

export interface SetTransition {
  key_relation: "same" | "adjacent" | "relative" | "energy" | null;
  bpm_delta_pct: number | null;
  halftime: boolean;
  key_unknown: boolean;
}

export interface SetTrack {
  position: number;
  track: LibraryTrack;
  transition: SetTransition | null;
}

export interface SetDetail {
  id: string;
  name: string;
  notes: string | null;
  source?: "manual" | "rekordbox";
  duration_ms: number;
  tracks: SetTrack[];
}

export interface SetSuggestion {
  track: LibraryTrack;
  transition: SetTransition;
  score: number;
}

// Wanted list — manual download queue (Chain 16).

export type WantedStatus = "wanted" | "found" | "dropped";

export interface SearchLink {
  label: string;
  url: string;
}

export interface WantedItem {
  id: string;
  artist: string;
  title: string;
  notes: string | null;
  url: string | null;
  origin: "manual" | "pipeline" | "rekordbox";
  status: WantedStatus;
  created_at: string;
  found_at: string | null;
  links: SearchLink[];
  library_track: LibraryTrack | null;
}

export interface WantedInput {
  artist: string;
  title: string;
  notes?: string | null;
  url?: string | null;
}

// Rekordbox playlist import — POST /sets/import/rekordbox (Chain 17).

export interface ImportedPlaylist {
  name: string;
  set_id: string | null;
  created: boolean;
  tracks: number;
  matched: number;
  truncated: boolean;
}

export interface RekordboxMissingTrack {
  artist: string;
  title: string;
  location: string;
  playlists: string[];
}

export interface RekordboxImportResult {
  playlists: ImportedPlaylist[];
  tracks_total: number;
  tracks_matched: number;
  missing_total: number;
  missing: RekordboxMissingTrack[];
  wanted_added: number;
}
