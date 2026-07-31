// Review inspector — full-detail view of a single review item. Alternates
// list, score breakdown, audio preview. Rekordbox-style: dense, monospaced,
// info-rich. Reuses existing WaveformPlayer + SpectrogramPanel from the
// chain-11 build (preserving their test invariants).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import {
  api,
  reviewDetailQueryKey,
  reviewQueryKey,
  trackQueryKey,
} from "@/api/client";
import type {
  ReviewActionResult,
  ReviewCandidate,
  ReviewDetail as ReviewDetailType,
} from "@/api/types";
import { SpectrogramPanel } from "@/review/SpectrogramPanel";
import { WaveformPlayer } from "@/review/WaveformPlayer";
import { CoverArt } from "@/shared/CoverArt";
import { Check, ChevronLeft, X } from "@/shared/icons";
import { Pill } from "@/shared/Pill";
import { useShortcut } from "@/hooks/useShortcuts";
import { useUiStore } from "@/store/ui";

const REVIEW_BUCKETS_TO_INVALIDATE = ["review", "pending", "failed"] as const;

function reasonHint(reason: string): { headline: string; body: string } {
  switch (reason) {
    case "confidence_gap":
      return {
        headline: "Top candidates scored too close to call",
        body: "The scoring worker found multiple strong matches with a score gap below the auto-approve threshold. Pick the one whose codec, bitrate, and uploader you trust.",
      };
    case "low_confidence":
      return {
        headline: "No candidate cleared the confidence floor",
        body: "Every result fell below the auto-approve confidence threshold. Listen and decide whether any of them is good enough for the library.",
      };
    case "ambiguous_metadata":
      return {
        headline: "Candidate metadata disagrees with Spotify",
        body: "Filename/uploader hints don't cleanly match the source artist or title. Confirm this is the right track before approving.",
      };
    case "not_extended_mix":
      return {
        headline: "⚠ No Extended Mix found",
        body: "The highest-scoring candidate is not an Extended Mix. Your DJ library only auto-accepts Extended Mixes — confirm this version is acceptable before approving.",
      };
    case "quality_mismatch":
      return {
        headline: "Best candidate is below the quality floor",
        body: "Either the codec, bitrate, or duration didn't meet the gear caps. You can approve anyway or reject and wait for a better source.",
      };
    default:
      return {
        headline: reason.replace(/_/g, " "),
        body: "Pick the candidate that best matches the source track.",
      };
  }
}

export function ReviewDetail() {
  const setView = useUiStore((s) => s.setView);
  const selectedReviewId = useUiStore((s) => s.selectedReviewId);

  if (!selectedReviewId) {
    return (
      <EmptyState
        message="No review selected."
        onBack={() => setView("review")}
      />
    );
  }
  return <ReviewDetailBody reviewId={selectedReviewId} />;
}

function ReviewDetailBody({ reviewId }: { reviewId: string }) {
  const qc = useQueryClient();
  const setView = useUiStore((s) => s.setView);
  const openReviewDetail = useUiStore((s) => s.openReviewDetail);

  const query = useQuery<ReviewDetailType>({
    queryKey: reviewDetailQueryKey(reviewId),
    queryFn: () => api.getReview(reviewId),
  });

  const invalidateAfterAction = useCallback(
    (next: ReviewActionResult) => {
      qc.invalidateQueries({ queryKey: reviewQueryKey });
      qc.invalidateQueries({ queryKey: reviewDetailQueryKey(reviewId) });
      for (const b of REVIEW_BUCKETS_TO_INVALIDATE) {
        qc.invalidateQueries({ queryKey: trackQueryKey(b) });
      }
      if (next.next_review_id) {
        openReviewDetail(next.next_review_id);
      } else {
        setView("review");
      }
    },
    [qc, reviewId, openReviewDetail, setView]
  );

  const approveMutation = useMutation<ReviewActionResult, Error, string>({
    mutationFn: (id) => api.approveReview(id),
    onSuccess: invalidateAfterAction,
  });
  const rejectMutation = useMutation<ReviewActionResult, Error, string>({
    mutationFn: (id) => api.rejectReview(id),
    onSuccess: invalidateAfterAction,
  });
  const archiveMutation = useMutation<ReviewActionResult, Error, string>({
    mutationFn: (id) => api.archiveReview(id),
    onSuccess: invalidateAfterAction,
  });

  const item = query.data;
  const onApprove = useCallback(() => {
    if (item) approveMutation.mutate(item.review_id);
  }, [approveMutation, item]);
  const onReject = useCallback(() => {
    if (item) rejectMutation.mutate(item.review_id);
  }, [rejectMutation, item]);
  const onArchive = useCallback(() => {
    if (item) archiveMutation.mutate(item.review_id);
  }, [archiveMutation, item]);

  useShortcut({ key: "ArrowRight", label: "Approve current review", handler: onApprove });
  useShortcut({ key: "ArrowLeft", label: "Reject current review", handler: onReject });
  useShortcut({ key: "ArrowUp", label: "Archive current review", handler: onArchive });

  if (query.isLoading) {
    return <EmptyState message="Loading review…" onBack={() => setView("review")} />;
  }
  if (query.error || !item) {
    return (
      <EmptyState
        message="Failed to load review."
        tone="stop"
        onBack={() => setView("review")}
      />
    );
  }

  const reason = reasonHint(item.reason);
  const allCandidates: ReviewCandidate[] = [item.candidate, ...item.alternates];

  return (
    <div className="grid-bg min-h-full">
      <div className="mx-auto max-w-5xl space-y-6 p-6">
        <BackButton onClick={() => setView("review")} />

        <section className="card overflow-hidden rounded-md">
          <div className="border-b border-surface-border bg-surface-input px-5 py-3">
            <div className="flex items-center gap-2 text-label">
              <span className="text-signal-warn">●</span>
              <span>Review · {item.mix_type}</span>
              <span className="ml-auto font-mono text-2xs text-neutral-600">
                {item.review_id.slice(0, 8)}
              </span>
            </div>
          </div>
          <div className="flex flex-col gap-5 p-5 sm:flex-row sm:items-end">
            <CoverArt artist={item.artist} size="lg" trackId={item.track_id} />
            <div className="min-w-0 flex-1">
              <p className="truncate text-2xs font-mono uppercase tracking-[0.18em] text-neutral-500">
                {item.artist}
              </p>
              <h1 className="mt-1 truncate text-3xl font-bold tracking-tight text-neutral-100">
                {item.title}
              </h1>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <Pill tone="accent" mono>
                  score {item.score}
                </Pill>
                <Pill tone="warn">{item.reason.replace(/_/g, " ")}</Pill>
                <span className="font-mono text-2xs text-neutral-500">
                  {formatDuration(item.duration_ms)}
                </span>
              </div>
              <div className="mt-4 flex flex-wrap gap-2">
                <ActionButton
                  tone="stop"
                  Icon={X}
                  label="Reject"
                  shortcut="←"
                  disabled={rejectMutation.isPending}
                  onClick={onReject}
                />
                <ActionButton
                  tone="info"
                  label="Archive"
                  shortcut="↑"
                  disabled={archiveMutation.isPending}
                  onClick={onArchive}
                />
                <ActionButton
                  tone="go"
                  Icon={Check}
                  label="Approve"
                  shortcut="→"
                  disabled={approveMutation.isPending}
                  onClick={onApprove}
                  primary
                />
              </div>
            </div>
          </div>
        </section>

        <section className="card rounded-md p-4">
          <div className="text-label mb-1">Why is this in review?</div>
          <p className="text-sm font-semibold text-signal-warn">{reason.headline}</p>
          <p className="mt-1 text-sm text-neutral-300">{reason.body}</p>
        </section>

        <section>
          <h2 className="text-label mb-2">Top match · audio preview</h2>
          <div className="card rounded-md p-4">
            <CandidateRow candidate={item.candidate} isTop />
            <div className="mt-4 well rounded p-3">
              <WaveformPlayer trackId={item.track_id} autoplay={false} />
            </div>
            <div className="mt-3">
              <SpectrogramPanel trackId={item.track_id} />
            </div>
          </div>
        </section>

        {item.alternates.length > 0 && (
          <section>
            <h2 className="text-label mb-2">
              Alternates · {item.alternates.length}
            </h2>
            <div className="panel divide-y divide-surface-border/50 rounded-md">
              {item.alternates.map((c) => (
                <div key={c.id} className="p-4">
                  <CandidateRow candidate={c} />
                </div>
              ))}
            </div>
          </section>
        )}

        <footer className="flex flex-wrap items-center gap-3 text-2xs text-neutral-600">
          <kbd className="rounded border border-surface-border bg-surface-input px-1.5 py-0.5 font-mono">
            →
          </kbd>
          <span>approve</span>
          <kbd className="rounded border border-surface-border bg-surface-input px-1.5 py-0.5 font-mono">
            ←
          </kbd>
          <span>reject</span>
          <kbd className="rounded border border-surface-border bg-surface-input px-1.5 py-0.5 font-mono">
            ↑
          </kbd>
          <span>archive</span>
          <span className="ml-auto">
            {allCandidates.length} candidate{allCandidates.length === 1 ? "" : "s"} · auto-advance to next on action
          </span>
        </footer>
      </div>
    </div>
  );
}

function CandidateRow({
  candidate,
  isTop,
}: {
  candidate: ReviewCandidate;
  isTop?: boolean;
}) {
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
      <div className="flex-1 min-w-0">
        <p className="truncate font-mono text-xs text-neutral-200">
          {candidate.filename}
        </p>
        <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-2xs text-neutral-500">
          <span className="font-semibold text-neutral-300">{candidate.uploader}</span>
          <span className="font-mono uppercase">{candidate.codec ?? "?"}</span>
          <span className="font-mono">{candidate.bitrate ?? "?"} kbps</span>
          <span className="font-mono">conf {Math.round((candidate.confidence ?? 0) * 100)}%</span>
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <Pill tone="accent" mono>
          score {candidate.score}
        </Pill>
        {isTop && (
          <Pill tone="go">TOP</Pill>
        )}
      </div>
    </div>
  );
}

function ActionButton({
  label,
  shortcut,
  Icon,
  tone,
  onClick,
  disabled,
  primary,
}: {
  label: string;
  shortcut?: string;
  Icon?: React.ComponentType<{ className?: string }>;
  tone: "go" | "stop" | "info";
  onClick: () => void;
  disabled?: boolean;
  primary?: boolean;
}) {
  const colors: Record<typeof tone, string> = {
    go: primary
      ? "bg-signal-go text-black hover:bg-signal-go/90"
      : "border border-signal-go/40 text-signal-go hover:bg-signal-go/10",
    stop: primary
      ? "bg-signal-stop text-white hover:bg-signal-stop/90"
      : "border border-signal-stop/40 text-signal-stop hover:bg-signal-stop/10",
    info: primary
      ? "bg-signal-info text-white hover:bg-signal-info/90"
      : "border border-signal-info/40 text-signal-info hover:bg-signal-info/10",
  };
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={
        "inline-flex items-center gap-1.5 rounded-md px-4 py-2 text-xs font-bold uppercase tracking-wider transition disabled:opacity-50 " +
        colors[tone]
      }
    >
      {Icon && <Icon className="h-3.5 w-3.5" />}
      {label}
      {shortcut && (
        <span className="ml-1 font-mono opacity-60">{shortcut}</span>
      )}
    </button>
  );
}

function EmptyState({
  message,
  tone = "dim",
  onBack,
}: {
  message: string;
  tone?: "dim" | "stop";
  onBack: () => void;
}) {
  return (
    <div className="grid-bg min-h-full">
      <div className="mx-auto max-w-3xl space-y-4 p-6">
        <BackButton onClick={onBack} />
        <div className="card rounded-md p-8 text-center">
          <p className={tone === "stop" ? "text-signal-stop" : "text-neutral-500"}>
            {message}
          </p>
        </div>
      </div>
    </div>
  );
}

function BackButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex items-center gap-1.5 rounded-full bg-surface-card px-3 py-1.5 text-2xs font-mono uppercase tracking-wider text-neutral-400 transition hover:bg-surface-hover hover:text-accent"
    >
      <ChevronLeft className="h-3 w-3" />
      Back
    </button>
  );
}

function formatDuration(ms: number): string {
  const total = Math.floor(ms / 1000);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}
