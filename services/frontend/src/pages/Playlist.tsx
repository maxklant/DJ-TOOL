// Playlist deep-dive — per-playlist view: header + per-bucket counts +
// all tracks (paged by bucket) + retry buttons for failed rows.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  api,
  playlistQueryKey,
  trackQueryKey,
} from "@/api/client";
import { Refresh } from "@/shared/icons";
import {
  BUCKETS,
  BUCKET_LABELS,
  type Bucket,
  type TrackSummary,
} from "@/api/types";
import {
  Inbox,
  Library as LibraryIcon,
} from "@/shared/icons";
import { StatusDot } from "@/shared/Pill";
import { RetryButton } from "@/shared/RetryButton";
import { bucketTone } from "@/shared/statusTone";
import {
  TrackFilterBar,
  filtersToApiExtras,
} from "@/shared/TrackFilterBar";
import { TrackTable } from "@/shared/TrackTable";
import { useUiStore } from "@/store/ui";

const RETRYABLE_STATUSES = new Set(["rejected", "failed_review", "downloading"]);

export function Playlist() {
  const selectedPlaylistId = useUiStore((s) => s.selectedPlaylistId);
  const setView = useUiStore((s) => s.setView);

  if (!selectedPlaylistId) {
    return (
      <EmptyState
        message="No playlist selected — pick one from the sidebar."
        onBack={() => setView("home")}
      />
    );
  }
  return <PlaylistBody playlistId={selectedPlaylistId} />;
}

function PlaylistBody({ playlistId }: { playlistId: string }) {
  const qc = useQueryClient();
  const setView = useUiStore((s) => s.setView);
  const [bucket, setBucket] = useState<Bucket>("done");
  const filters = useUiStore((s) => s.playlistFilters);
  const setFilters = useUiStore((s) => s.setPlaylistFilters);
  const extras = filtersToApiExtras(filters);

  const retryAll = useMutation({
    mutationFn: () => api.retryAllFailed(playlistId),
    onSuccess: () => {
      for (const b of BUCKETS) {
        qc.invalidateQueries({ queryKey: trackQueryKey(b) });
      }
      qc.invalidateQueries({ queryKey: playlistQueryKey(playlistId) });
    },
  });

  const playlistQuery = useQuery({
    queryKey: playlistQueryKey(playlistId),
    queryFn: () => api.getPlaylist(playlistId),
  });

  const tracksQuery = useQuery({
    queryKey: [...trackQueryKey(bucket), playlistId, extras],
    queryFn: () =>
      api.listTracks(bucket, 500, playlistId, undefined, extras),
  });

  if (playlistQuery.isLoading) {
    return <EmptyState message="Loading playlist…" onBack={() => setView("home")} />;
  }
  if (playlistQuery.error || !playlistQuery.data) {
    return (
      <EmptyState
        message="Failed to load playlist."
        tone="stop"
        onBack={() => setView("home")}
      />
    );
  }

  const p = playlistQuery.data;
  const counts = p.counts;
  const rows: TrackSummary[] = tracksQuery.data?.items ?? [];

  return (
    <div className="grid-bg min-h-full">
      <div className="mx-auto max-w-screen-2xl space-y-5 p-6">
        <button
          type="button"
          onClick={() => setView("home")}
          className="text-2xs font-mono uppercase tracking-wider text-neutral-500 hover:text-accent"
        >
          ← Home
        </button>

        <header className="card rounded-md p-5">
          <div className="flex items-center gap-2 text-label">
            <Inbox className="h-3 w-3" />
            <span>Playlist · {p.spotify_id.slice(0, 12)}…</span>
          </div>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-neutral-100">
            {p.name}
          </h1>
          <p className="mt-1 font-mono text-2xs text-neutral-600">
            {counts.total} total · {counts.done} exported · {counts.failed} failed
            {counts.review ? ` · ${counts.review} review` : ""}
            {counts.in_progress ? ` · ${counts.in_progress} in progress` : ""}
          </p>
          <div className="mt-4 grid grid-cols-2 gap-2 md:grid-cols-5">
            {BUCKETS.map((b) => (
              <BucketChip
                key={b}
                bucket={b}
                count={counts[b]}
                isActive={b === bucket}
                onClick={() => setBucket(b)}
              />
            ))}
          </div>
        </header>

        <TrackFilterBar value={filters} onChange={setFilters} />

        <section>
          <div className="mb-2 flex items-center justify-between gap-3">
            <h2 className="text-label flex items-center gap-2">
              <LibraryIcon className="h-3 w-3 text-accent" />
              {BUCKET_LABELS[bucket]} · {tracksQuery.data?.total ?? rows.length}
            </h2>
            <div className="flex items-center gap-3">
              {bucket === "failed" && (tracksQuery.data?.total ?? 0) > 0 && (
                <button
                  type="button"
                  onClick={() => retryAll.mutate()}
                  disabled={retryAll.isPending || retryAll.isSuccess}
                  className="inline-flex items-center gap-1.5 rounded border border-accent/40 px-2.5 py-1 font-mono text-2xs uppercase tracking-wider text-accent transition hover:bg-accent/10 disabled:opacity-60"
                >
                  <Refresh className="h-3 w-3" />
                  {retryAll.isPending
                    ? "Queuing…"
                    : retryAll.isSuccess
                      ? `Queued ${retryAll.data?.retried ?? ""} ✓`
                      : "Retry all failed"}
                </button>
              )}
              <span className="text-2xs font-mono text-neutral-600">
                Click a row to open the inspector
              </span>
            </div>
          </div>
          <TrackTable
            tracks={rows.map((t) => ({
              id: t.id,
              artist: t.artist,
              title: t.title,
              status: t.status,
              duration_ms: t.duration_ms,
              created_at: t.created_at,
              bpm: t.bpm,
              camelot_key: t.camelot_key,
            }))}
            loading={tracksQuery.isPending}
            empty={`No ${BUCKET_LABELS[bucket]} tracks in this playlist`}
            onRowClick={(t) => useUiStore.getState().openTrack(t.id)}
            renderActions={
              bucket === "failed" || bucket === "in_progress"
                ? (t) =>
                    RETRYABLE_STATUSES.has(t.status) ? (
                      <RetryButton trackId={t.id} />
                    ) : null
                : undefined
            }
          />
        </section>
      </div>
    </div>
  );
}

function BucketChip({
  bucket,
  count,
  isActive,
  onClick,
}: {
  bucket: Bucket;
  count: number;
  isActive: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={
        "flex flex-col gap-0.5 rounded-md border p-2 text-left transition " +
        (isActive
          ? "border-accent/40 bg-accent/15 text-accent"
          : "border-surface-border bg-surface-card text-neutral-400 hover:border-neutral-700 hover:text-neutral-100")
      }
    >
      <div className="flex items-center gap-1.5">
        <StatusDot tone={bucketTone(bucket)} />
        <span className="text-2xs font-semibold uppercase tracking-wider">
          {BUCKET_LABELS[bucket]}
        </span>
      </div>
      <span className="font-mono text-xl font-bold text-neutral-100">
        {count}
      </span>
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
        <button
          type="button"
          onClick={onBack}
          className="text-2xs font-mono uppercase tracking-wider text-neutral-500 hover:text-accent"
        >
          ← Home
        </button>
        <div className="card rounded-md p-8 text-center">
          <p className={tone === "stop" ? "text-signal-stop" : "text-neutral-500"}>
            {message}
          </p>
        </div>
      </div>
    </div>
  );
}
