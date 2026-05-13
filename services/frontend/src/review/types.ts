export type {
  ReviewCandidate,
  ReviewItem,
  ReviewList,
  ReviewDetail,
  ReviewActionResult,
} from "@/api/types";

export type SwipeAction = "approve" | "reject" | "archive";

export interface SwipeCardCallbacks {
  onApprove: () => void;
  onReject: () => void;
  onArchive: () => void;
}
