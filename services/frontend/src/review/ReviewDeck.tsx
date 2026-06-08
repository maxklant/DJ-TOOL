import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import {
  api,
  reviewQueryKey,
  trackQueryKey,
} from "@/api/client";
import { useShortcut } from "@/hooks/useShortcuts";
import type { ReviewActionResult, ReviewList } from "@/api/types";
import { SpectrogramPanel } from "@/review/SpectrogramPanel";
import { SwipeCard } from "@/review/SwipeCard";
import { WaveformPlayer } from "@/review/WaveformPlayer";
import { useReviewDeckStore } from "@/review/store";
import { useUiStore } from "@/store/ui";

const REVIEW_BUCKETS_TO_INVALIDATE = ["review", "pending", "failed"] as const;

export function ReviewDeck() {
  const qc = useQueryClient();
  const index = useReviewDeckStore((s) => s.index);
  const advance = useReviewDeckStore((s) => s.advance);
  const retreat = useReviewDeckStore((s) => s.retreat);
  const openReviewDetail = useUiStore((s) => s.openReviewDetail);

  const query = useQuery<ReviewList>({
    queryKey: reviewQueryKey,
    queryFn: () => api.listReview(),
  });

  const items = query.data?.items ?? [];
  const current = items[index];

  const invalidateAfterAction = useCallback(() => {
    qc.invalidateQueries({ queryKey: reviewQueryKey });
    for (const b of REVIEW_BUCKETS_TO_INVALIDATE) {
      qc.invalidateQueries({ queryKey: trackQueryKey(b) });
    }
  }, [qc]);

  const approveMutation = useMutation<ReviewActionResult, Error, string>({
    mutationFn: (id) => api.approveReview(id),
    onSuccess: () => {
      advance();
      invalidateAfterAction();
    },
  });
  const rejectMutation = useMutation<ReviewActionResult, Error, string>({
    mutationFn: (id) => api.rejectReview(id),
    onSuccess: () => {
      advance();
      invalidateAfterAction();
    },
  });
  const archiveMutation = useMutation<ReviewActionResult, Error, string>({
    mutationFn: (id) => api.archiveReview(id),
    onSuccess: () => {
      advance();
      invalidateAfterAction();
    },
  });

  const onApprove = useCallback(() => {
    if (current) approveMutation.mutate(current.review_id);
  }, [approveMutation, current]);
  const onReject = useCallback(() => {
    if (current) rejectMutation.mutate(current.review_id);
  }, [rejectMutation, current]);
  const onArchive = useCallback(() => {
    if (current) archiveMutation.mutate(current.review_id);
  }, [archiveMutation, current]);

  useShortcut({ key: "ArrowRight", label: "Approve current review", handler: onApprove });
  useShortcut({ key: "ArrowLeft", label: "Reject current review", handler: onReject });
  useShortcut({ key: "ArrowUp", label: "Archive current review", handler: onArchive });
  useShortcut({ key: "n", label: "Next card (no decision)", handler: advance });
  useShortcut({ key: "p", label: "Previous card", handler: retreat });

  if (query.isLoading) {
    return <p className="p-6 text-sm text-neutral-500">Loading review queue…</p>;
  }
  if (query.error) {
    return <p className="p-6 text-sm text-rose-500">Failed to load review queue.</p>;
  }
  if (items.length === 0) {
    return (
      <div className="p-10 text-center" data-testid="review-empty">
        <p className="text-lg font-semibold text-neutral-700 dark:text-neutral-200">
          No reviews pending.
        </p>
        <p className="mt-2 text-sm text-neutral-500">
          Tracks land here when the scoring worker's confidence gap is too small to auto-approve.
        </p>
      </div>
    );
  }
  if (!current) {
    return (
      <div className="p-10 text-center" data-testid="review-done">
        <p className="text-lg font-semibold text-neutral-700 dark:text-neutral-200">
          Deck complete. {items.length} reviews handled this session.
        </p>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <div className="mb-3 flex items-center justify-between gap-3 px-2 text-xs text-neutral-500">
        <span className="font-mono">
          {index + 1} / {items.length}
        </span>
        <button
          type="button"
          onClick={() => openReviewDetail(current.review_id)}
          className="rounded-full bg-surface-raised px-3 py-1 text-[11px] font-semibold uppercase tracking-wider text-neutral-300 transition hover:bg-surface-hover hover:text-accent"
        >
          Open inspector →
        </button>
        <span className="hidden font-mono sm:inline">
          → approve · ← reject · ↑ archive · n next · p prev
        </span>
      </div>
      <SwipeCard
        item={current}
        onApprove={onApprove}
        onReject={onReject}
        onArchive={onArchive}
      >
        <div className="flex flex-col gap-3">
          <WaveformPlayer trackId={current.track_id} autoplay />
          <SpectrogramPanel trackId={current.track_id} />
        </div>
      </SwipeCard>
    </div>
  );
}
