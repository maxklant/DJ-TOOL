import { useQuery } from "@tanstack/react-query";

import { api, trackQueryKey } from "@/api/client";
import {
  BUCKET_LABELS,
  type Bucket,
  type TrackSummary,
} from "@/api/types";

interface Props {
  bucket: Bucket;
}

const BUCKET_RING: Record<Bucket, string> = {
  pending: "ring-bucket-pending/30",
  in_progress: "ring-bucket-progress/30",
  review: "ring-bucket-review/30",
  failed: "ring-bucket-failed/30",
  done: "ring-bucket-done/30",
};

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

  return (
    <section
      aria-label={BUCKET_LABELS[bucket]}
      className={
        "flex h-full flex-col rounded-lg bg-white p-4 shadow-sm ring-1 dark:bg-neutral-900 " +
        BUCKET_RING[bucket]
      }
    >
      <header className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className={"h-2 w-2 rounded-full " + BUCKET_DOT[bucket]} />
          <h2 className="text-sm font-semibold tracking-tight">
            {BUCKET_LABELS[bucket]}
          </h2>
        </div>
        <span className="font-mono text-xs text-neutral-500" data-testid={`count-${bucket}`}>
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
              <TrackRow key={item.id} item={item} />
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

function TrackRow({ item }: { item: TrackSummary }) {
  return (
    <li className="rounded-md border border-neutral-200 px-3 py-2 text-sm dark:border-neutral-800">
      <div className="flex items-baseline justify-between gap-3">
        <p className="truncate font-medium" title={`${item.artist} — ${item.title}`}>
          <span className="text-neutral-600 dark:text-neutral-400">{item.artist}</span>
          <span className="px-1 text-neutral-400">·</span>
          <span>{item.title}</span>
        </p>
        <span className="shrink-0 font-mono text-[10px] uppercase tracking-wider text-neutral-500">
          {item.status}
        </span>
      </div>
      {item.review_reason && (
        <p className="mt-1 text-xs text-bucket-review">{item.review_reason}</p>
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
    tone === "muted"
      ? "text-neutral-500"
      : "text-bucket-failed";
  return <p className={"py-6 text-center text-xs " + color}>{children}</p>;
}
