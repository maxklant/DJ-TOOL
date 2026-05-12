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
