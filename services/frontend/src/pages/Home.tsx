// Home — overview dashboard. Top-of-queue review card, pipeline state per
// bucket, recent exports. Rekordbox-style: dense, monospaced metrics.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, reviewQueryKey, trackQueryKey } from "@/api/client";
import {
  BUCKETS,
  BUCKET_LABELS,
  type Bucket,
  type ReviewItem,
  type TrackSummary,
} from "@/api/types";
import { CoverArt } from "@/shared/CoverArt";
import { Flame, PlayCircle } from "@/shared/icons";
import { Pill, StatusDot } from "@/shared/Pill";
import { RetryButton } from "@/shared/RetryButton";
import { bucketTone, statusLabel, statusTone } from "@/shared/statusTone";
import { useUiStore } from "@/store/ui";

export function Home() {
  return (
    <div className="grid-bg">
      <div className="mx-auto max-w-screen-2xl space-y-6 p-6">
        <PipelineRow />
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="lg:col-span-2 space-y-6">
            <ReviewHero />
            <RecentExports />
          </div>
          <div className="space-y-6">
            <FailedTab />
          </div>
        </div>
      </div>
    </div>
  );
}

function PipelineRow() {
  return (
    <section>
      <div className="mb-2 flex items-baseline justify-between">
        <h2 className="text-label">Pipeline · live state</h2>
        <span className="text-2xs text-neutral-600">5 buckets</span>
      </div>
      <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
        {BUCKETS.map((b) => (
          <BucketCard key={b} bucket={b} />
        ))}
      </div>
    </section>
  );
}

function BucketCard({ bucket }: { bucket: Bucket }) {
  const setActiveBucket = useUiStore((s) => s.setActiveBucket);
  const setView = useUiStore((s) => s.setView);
  const { data } = useQuery({
    queryKey: trackQueryKey(bucket),
    queryFn: () => api.listTracks(bucket, 20),
  });
  const total = data?.total ?? 0;
  return (
    <button
      type="button"
      onClick={() => {
        setActiveBucket(bucket);
        setView("library");
      }}
      className="card flex flex-col gap-1 rounded-md p-3 text-left transition hover:border-accent/40"
    >
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <StatusDot tone={bucketTone(bucket)} pulse={total > 0} />
          <span className="text-xs font-semibold text-neutral-200">
            {BUCKET_LABELS[bucket]}
          </span>
        </div>
      </div>
      <div className="flex items-baseline gap-2">
        <span className="font-mono text-3xl font-bold text-neutral-100">
          {total}
        </span>
        <span className="text-2xs uppercase text-neutral-500">tracks</span>
      </div>
    </button>
  );
}

function ReviewHero() {
  const { data, isPending } = useQuery({
    queryKey: reviewQueryKey,
    queryFn: () => api.listReview(5),
  });
  const openReviewDetail = useUiStore((s) => s.openReviewDetail);
  const setView = useUiStore((s) => s.setView);

  const total = data?.total ?? 0;
  const top = data?.items[0];

  if (isPending) {
    return <div className="card h-44 animate-pulse rounded-md" />;
  }
  if (!top) {
    return (
      <div className="card rounded-md p-6">
        <h2 className="text-label flex items-center gap-2">
          <Flame className="h-3 w-3" />
          Review queue
        </h2>
        <p className="mt-2 text-sm text-neutral-300">
          Nothing waiting on you. Library is in good shape.
        </p>
      </div>
    );
  }

  return (
    <div className="card overflow-hidden rounded-md">
      <div className="flex items-center justify-between border-b border-surface-border bg-surface-input px-4 py-2">
        <div className="flex items-center gap-2 text-label">
          <Flame className="h-3 w-3 text-signal-warn" />
          <span>Top of review queue</span>
        </div>
        <button
          type="button"
          onClick={() => setView("review")}
          className="text-2xs font-mono uppercase tracking-wider text-neutral-400 hover:text-accent"
        >
          Open deck · {total}
        </button>
      </div>
      <button
        type="button"
        onClick={() => openReviewDetail(top.review_id)}
        className="flex w-full items-center gap-4 p-4 text-left transition hover:bg-surface-hover"
      >
        <CoverArt artist={top.artist} size="md" trackId={top.track_id} />
        <div className="min-w-0 flex-1">
          <p className="truncate text-xs uppercase tracking-wider text-neutral-500">
            {top.artist}
          </p>
          <p className="truncate text-xl font-semibold text-neutral-100">
            {top.title}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Pill tone="accent" mono>
              score {top.score}
            </Pill>
            <Pill tone="warn">{top.reason.replace(/_/g, " ")}</Pill>
            <span className="text-2xs text-neutral-500">{top.mix_type}</span>
          </div>
        </div>
        <span className="hidden shrink-0 rounded bg-accent px-3 py-1.5 text-2xs font-bold uppercase tracking-wider text-black sm:inline">
          Inspect →
        </span>
      </button>
    </div>
  );
}

function RecentExports() {
  const { data, isPending } = useQuery({
    queryKey: trackQueryKey("done"),
    queryFn: () => api.listTracks("done", 8),
  });
  const items = data?.items ?? [];
  if (isPending) return <div className="card h-44 animate-pulse rounded-md" />;
  return (
    <div className="card overflow-hidden rounded-md">
      <div className="flex items-center justify-between border-b border-surface-border bg-surface-input px-4 py-2">
        <div className="flex items-center gap-2 text-label">
          <PlayCircle className="h-3 w-3 text-signal-go" />
          <span>Recently in library</span>
        </div>
        <span className="text-2xs font-mono text-neutral-600">
          {data?.total ?? 0} total
        </span>
      </div>
      {items.length === 0 ? (
        <div className="p-6 text-center text-sm text-neutral-500">
          Nothing exported yet.
        </div>
      ) : (
        <ul className="divide-y divide-surface-border/50">
          {items.slice(0, 6).map((t) => (
            <RecentRow key={t.id} t={t} />
          ))}
        </ul>
      )}
    </div>
  );
}

function RecentRow({ t }: { t: TrackSummary }) {
  const openTrack = useUiStore((s) => s.openTrack);
  return (
    <li
      onClick={() => openTrack(t.id)}
      className="flex cursor-pointer items-center gap-3 px-4 py-2 transition hover:bg-surface-hover"
    >
      <CoverArt artist={t.artist} size="xs" trackId={t.id} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm text-neutral-100">{t.title}</p>
        <p className="truncate text-2xs text-neutral-500">{t.artist}</p>
      </div>
      <StatusDot tone={statusTone(t.status)} />
      <span className="font-mono text-2xs uppercase text-neutral-500">
        {statusLabel(t.status)}
      </span>
    </li>
  );
}

function FailedTab() {
  const qc = useQueryClient();
  const { data, isPending } = useQuery({
    queryKey: trackQueryKey("failed"),
    queryFn: () => api.listTracks("failed", 6),
  });
  const retryAll = useMutation({
    mutationFn: () => api.retryAllFailed(),
    onSuccess: () => {
      for (const b of BUCKETS) {
        qc.invalidateQueries({ queryKey: trackQueryKey(b) });
      }
    },
  });

  const items = data?.items ?? [];
  const total = data?.total ?? 0;

  if (isPending) return <div className="card h-44 animate-pulse rounded-md" />;
  return (
    <div className="card overflow-hidden rounded-md">
      <div className="flex items-center justify-between border-b border-surface-border bg-surface-input px-4 py-2">
        <div className="flex items-center gap-2 text-label">
          <StatusDot tone="stop" />
          <span>Needs retry</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-2xs font-mono text-neutral-600">{total}</span>
          {total > 0 && (
            <button
              type="button"
              onClick={() => retryAll.mutate()}
              disabled={retryAll.isPending || retryAll.isSuccess}
              className="rounded border border-accent/40 px-2 py-0.5 font-mono text-2xs uppercase tracking-wider text-accent transition hover:bg-accent/10 disabled:opacity-60"
            >
              {retryAll.isPending
                ? "Queuing…"
                : retryAll.isSuccess
                  ? `Queued ${retryAll.data?.retried ?? ""} ✓`
                  : "Retry all"}
            </button>
          )}
        </div>
      </div>
      {items.length === 0 ? (
        <div className="p-6 text-center text-sm text-neutral-500">
          Nothing failed.
        </div>
      ) : (
        <ul className="divide-y divide-surface-border/50">
          {items.map((t) => (
            <FailedRow key={t.id} t={t} />
          ))}
        </ul>
      )}
    </div>
  );
}

function FailedRow({ t }: { t: TrackSummary }) {
  const openTrack = useUiStore((s) => s.openTrack);
  return (
    <li className="flex items-start gap-3 px-4 py-2 transition hover:bg-surface-hover">
      <div
        className="min-w-0 flex-1 cursor-pointer"
        onClick={() => openTrack(t.id)}
      >
        <p className="truncate text-sm text-neutral-100">{t.title}</p>
        <p className="truncate text-2xs text-neutral-500">{t.artist}</p>
        {t.review_reason && (
          <p className="mt-1 truncate text-2xs uppercase tracking-wider text-signal-stop">
            {t.review_reason.replace(/_/g, " ")}
          </p>
        )}
      </div>
      <RetryButton trackId={t.id} />
    </li>
  );
}

interface ReviewProps {
  item: ReviewItem;
}
// helper kept here so future review widgets can re-use the props shape
export type { ReviewProps };
