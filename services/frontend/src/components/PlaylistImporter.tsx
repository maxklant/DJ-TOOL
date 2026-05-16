import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { ApiError, api, trackQueryKey } from "@/api/client";
import { BUCKETS, type SpotifyIngestResponse } from "@/api/types";

// Compact playlist-import form in the TopBar. Backed by POST /ingest/spotify
// which runs the spotify-worker ingestion service in-process.
//
// OAuth bootstrap is still CLI-only — on first use the api returns 401 with
// the "run python -m app.cli auth-url..." message, which we surface verbatim.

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
          placeholder="Spotify playlist URL or id"
          aria-label="Spotify playlist URL or id"
          disabled={mutation.isPending}
          className="w-48 rounded-md border border-neutral-300 bg-white px-2 py-1 text-xs placeholder:text-neutral-400 focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent disabled:opacity-50 md:w-64 dark:border-neutral-700 dark:bg-neutral-900 dark:placeholder:text-neutral-500"
        />
        <button
          type="submit"
          disabled={mutation.isPending || !value.trim()}
          aria-label="Import playlist"
          className="rounded-md bg-accent px-2.5 py-1 text-xs font-medium text-white shadow-sm transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {mutation.isPending ? "Importing…" : "Import"}
        </button>
      </form>
      {status.kind === "success" && (
        <div
          role="status"
          className="absolute right-0 top-full mt-1 w-72 rounded-md border border-green-300 bg-green-50 px-3 py-2 text-xs text-green-800 shadow-md dark:border-green-800 dark:bg-green-950/80 dark:text-green-200"
        >
          <div className="font-semibold">{status.result.name}</div>
          <div>
            {status.result.new_track_count} new / {status.result.track_count} tracks
            {!status.result.snapshot_changed && " (unchanged snapshot)"}
          </div>
          <button
            type="button"
            onClick={() => setStatus({ kind: "idle" })}
            className="mt-1 text-[10px] uppercase tracking-wide opacity-70 hover:opacity-100"
          >
            Dismiss
          </button>
        </div>
      )}
      {status.kind === "error" && (
        <div
          role="alert"
          className="absolute right-0 top-full mt-1 w-80 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-800 shadow-md dark:border-red-800 dark:bg-red-950/80 dark:text-red-200"
        >
          <div className="font-semibold">Import failed</div>
          <div className="break-words">{status.message}</div>
          <button
            type="button"
            onClick={() => setStatus({ kind: "idle" })}
            className="mt-1 text-[10px] uppercase tracking-wide opacity-70 hover:opacity-100"
          >
            Dismiss
          </button>
        </div>
      )}
    </div>
  );
}
