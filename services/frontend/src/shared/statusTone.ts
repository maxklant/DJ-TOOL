// Map TrackStatus enum values to UI signal tones. Centralized so every
// page renders status with the same colour vocabulary.
import type { Bucket } from "@/api/types";

type Tone = "go" | "warn" | "stop" | "info" | "dim" | "accent";

export function bucketTone(bucket: Bucket): Tone {
  switch (bucket) {
    case "done":
      return "go";
    case "review":
      return "warn";
    case "failed":
      return "stop";
    case "in_progress":
      return "info";
    case "pending":
    default:
      return "dim";
  }
}

export function statusTone(status: string): Tone {
  if (status === "exported") return "go";
  if (status === "rejected" || status === "failed_review") return "stop";
  if (status === "fingerprinted" || status === "enriching" || status === "pending_enrichment") return "accent";
  if (
    status === "downloading" ||
    status === "validating" ||
    status === "searching" ||
    status === "scored"
  )
    return "info";
  if (status === "normalized" || status === "downloaded") return "info";
  return "dim";
}

export function statusLabel(status: string): string {
  // Human-readable conversion of the snake_case enum.
  return status.replace(/_/g, " ");
}
