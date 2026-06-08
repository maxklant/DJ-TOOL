// Compact Spotify import input in the top bar. Pulls from existing
// POST /ingest/spotify endpoint.
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { ApiError, api, trackQueryKey } from "@/api/client";
import { BUCKETS, type SpotifyIngestResponse } from "@/api/types";
import { Upload, X } from "@/shared/icons";

type Status =
  | { kind: "idle" }
  | { kind: "pending" }
  | { kind: "success"; result: SpotifyIngestResponse }
  | { kind: "error"; message: string };

export function PlaylistImporter() {
  const qc = useQueryClient();
  const [value, setValue] = useState("");
  const [status, setStatus] = useState<Status>({ kind: "idle" });

  const mutation = useMutation({
    mutationFn: (playlist: string) => api.ingestSpotify(playlist),
    onSuccess: (result) => {
      setStatus({ kind: "success", result });
      setValue("");
      for (const bucket of BUCKETS) {
        qc.invalidateQueries({ queryKey: trackQueryKey(bucket) });
      }
    },
    onError: (err: unknown) => {
      const message =
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : "unknown error";
      setStatus({ kind: "error", message });
    },
  });

  function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    const trimmed = value.trim();
    if (!trimmed) return;
    setStatus({ kind: "pending" });
    mutation.mutate(trimmed);
  }

  return (
    <div className="relative">
      <form onSubmit={onSubmit} className="flex items-center gap-1.5">
        <input
          type="text"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder="Drop Spotify playlist URL…"
          aria-label="Spotify playlist URL or id"
          disabled={mutation.isPending}
          className="w-56 rounded border border-surface-border bg-surface-input px-2 py-1 text-xs text-neutral-100 placeholder:text-neutral-600 focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent disabled:opacity-50 md:w-72"
        />
        <button
          type="submit"
          disabled={mutation.isPending || !value.trim()}
          aria-label="Import playlist"
          className="inline-flex items-center gap-1 rounded bg-accent px-2.5 py-1 text-2xs font-bold uppercase tracking-wider text-black transition hover:bg-accent-soft disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Upload className="h-3 w-3" />
          {mutation.isPending ? "…" : "Import"}
        </button>
      </form>
      {status.kind === "success" && (
        <div
          role="status"
          className="absolute right-0 top-full z-50 mt-1 w-80 rounded-md border border-signal-go/40 bg-signal-go/10 px-3 py-2 text-xs text-signal-go shadow-glowGo"
        >
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="font-semibold">{status.result.name}</div>
              <div className="text-2xs text-signal-go/80">
                {status.result.new_track_count} new / {status.result.track_count} tracks
                {!status.result.snapshot_changed && " (no change)"}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setStatus({ kind: "idle" })}
              className="text-signal-go/60 hover:text-signal-go"
              aria-label="Dismiss"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        </div>
      )}
      {status.kind === "error" && (
        <div
          role="alert"
          className="absolute right-0 top-full z-50 mt-1 w-96 rounded-md border border-signal-stop/40 bg-signal-stop/10 px-3 py-2 text-xs text-signal-stop"
        >
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="font-semibold">Import failed</div>
              <div className="break-words text-2xs text-signal-stop/80">
                {status.message}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setStatus({ kind: "idle" })}
              className="text-signal-stop/60 hover:text-signal-stop"
              aria-label="Dismiss"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
