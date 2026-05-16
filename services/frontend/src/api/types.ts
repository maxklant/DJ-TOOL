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

export interface TrackSummary {
  id: string;
  artist: string;
  title: string;
  status: string;
  duration_ms: number;
  created_at: string;
  bucket: Bucket;
  review_reason: string | null;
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

export type View = "dashboard" | "review";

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
