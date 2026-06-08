import { useQuery } from "@tanstack/react-query";

import { api, reviewQueryKey, trackQueryKey } from "@/api/client";
import {
  BUCKET_LABELS,
  type Bucket,
  type ReviewList,
  type TrackSummary,
} from "@/api/types";
import { useUiStore } from "@/store/ui";

interface Props {
  bucket: Bucket;
}

const BUCKET_DOT: Record<Bucket, string> = {
  pending: "bg-bucket-pending",
  in_progress: "bg-bucket-progress",
  review: "bg-bucket-review",
  failed: "bg-bucket-failed",
  done: "bg-bucket-done",
};

export function QueuePanel({ bucket }: Props) {
  const { data, isPending, isError, refetch } = useQuery({
    queryKey: trackQueryKey(bucket),
    queryFn: () => api.listTracks(bucket),
  });
  // For the review bucket, also pull /review so click-to-inspect works.
  const reviewQuery = useQuery<ReviewList>({
    queryKey: reviewQueryKey,
    queryFn: () => api.listReview(),
    enabled: bucket === "review",
  });
  const trackToReview = new Map<string, string>();
  for (const r of reviewQuery.data?.items ?? []) {
    trackToReview.set(r.track_id, r.review_id);
  }

  return (
    <section
      aria-label={BUCKET_LABELS[bucket]}
      className="flex h-full flex-col rounded-2xl border border-surface-border bg-surface-raised p-4 shadow-tile"
    >
      <header className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className={"h-2 w-2 rounded-full " + BUCKET_DOT[bucket]} />
          <h2 className="text-sm font-semibold tracking-tight text-neutral-100">
            {BUCKET_LABELS[bucket]}
          </h2>
        </div>
        <span
          className="font-mono text-xs text-neutral-400"
          data-testid={`count-${bucket}`}
        >
          {data?.total ?? 0}
        </span>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {isPending && <PanelMessage tone="muted">Loading…</PanelMessage>}
        {isError && (
          <PanelMessage tone="error">
            Failed to load.{" "}
            <button
              type="button"
              onClick={() => refetch()}
              className="underline underline-offset-2"
            >
              Retry
            </button>
          </PanelMessage>
        )}
        {!isPending && !isError && data && data.items.length === 0 && (
          <PanelMessage tone="muted">Empty</PanelMessage>
        )}
        {!isPending && !isError && data && data.items.length > 0 && (
          <ul className="space-y-1.5">
            {data.items.map((item) => (
              <TrackRow
                key={item.id}
                item={item}
                reviewId={trackToReview.get(item.id) ?? null}
              />
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

function TrackRow({
  item,
  reviewId,
}: {
  item: TrackSummary;
  reviewId: string | null;
}) {
  const openReviewDetail = useUiStore((s) => s.openReviewDetail);
  const clickable = reviewId !== null;

  const body = (
    <>
      <div className="flex items-baseline justify-between gap-3">
        <p
          className="truncate font-medium text-neutral-100"
          title={`${item.artist} — ${item.title}`}
        >
          <span className="text-neutral-400">{item.artist}</span>
          <span className="px-1 text-neutral-600">·</span>
          <span>{item.title}</span>
        </p>
        <span className="shrink-0 font-mono text-[10px] uppercase tracking-wider text-neutral-500">
          {item.status}
        </span>
      </div>
      {item.review_reason && (
        <p className="mt-1 text-xs text-bucket-review">{item.review_reason}</p>
      )}
    </>
  );

  return (
    <li>
      {clickable ? (
        <button
          type="button"
          onClick={() => openReviewDetail(reviewId as string)}
          className="block w-full rounded-lg border border-surface-border bg-surface-inset px-3 py-2 text-left text-sm transition hover:bg-surface-hover"
        >
          {body}
        </button>
      ) : (
        <div className="block w-full rounded-lg border border-surface-border bg-surface-inset px-3 py-2 text-left text-sm">
          {body}
        </div>
      )}
    </li>
  );
}

function PanelMessage({
  tone,
  children,
}: {
  tone: "muted" | "error";
  children: React.ReactNode;
}) {
  const color =
    tone === "muted" ? "text-neutral-500" : "text-bucket-failed";
  return <p className={"py-6 text-center text-xs " + color}>{children}</p>;
}
