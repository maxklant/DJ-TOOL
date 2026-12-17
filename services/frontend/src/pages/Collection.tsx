// Collection — the NAS library (Chain 12). Read-only view of every track the
// homelab sorter filed into `bibliotheek`: search, filter on genre folder,
// BPM, Camelot key and length, and preview a track in the browser.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import {
  api,
  libraryGenresQueryKey,
  libraryQueryKey,
  libraryStatusQueryKey,
} from "@/api/client";
import type { LibraryScanStatus, LibraryTrack } from "@/api/types";
import { Disc, PlayCircle, Refresh, Search, X } from "@/shared/icons";
import { KeyBpmBadge } from "@/shared/KeyBpmBadge";
import {
  EMPTY_FILTERS,
  TrackFilterBar,
  filtersToApiExtras,
  type TrackFilters,
} from "@/shared/TrackFilterBar";

const PAGE_SIZE = 100;
const SEARCH_DEBOUNCE_MS = 200;

export function Collection() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [genre, setGenre] = useState("");
  const [filters, setFilters] = useState<TrackFilters>(EMPTY_FILTERS);
  const [page, setPage] = useState(0);
  const [playing, setPlaying] = useState<LibraryTrack | null>(null);

  const q = useDebouncedValue(search, SEARCH_DEBOUNCE_MS).trim();
  const extras = filtersToApiExtras(filters);

  useEffect(() => setPage(0), [q, genre, filters]);

  const { data, isPending, isError } = useQuery({
    queryKey: [...libraryQueryKey, q, genre, extras, page],
    queryFn: () =>
      api.listLibrary({
        ...extras,
        q: q || undefined,
        genre: genre || undefined,
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
      }),
  });
  const { data: genres } = useQuery({
    queryKey: libraryGenresQueryKey,
    queryFn: api.listLibraryGenres,
  });
  const { data: status } = useQuery({
    queryKey: libraryStatusQueryKey,
    queryFn: api.getLibraryStatus,
    refetchInterval: (query) =>
      query.state.data?.state === "bezig" ? 5_000 : 60_000,
  });

  // A scan that just finished can change every list on this page.
  const finishedAt = status?.finished_at;
  useEffect(() => {
    if (!finishedAt) return;
    queryClient.invalidateQueries({ queryKey: libraryQueryKey });
    queryClient.invalidateQueries({ queryKey: libraryGenresQueryKey });
  }, [finishedAt, queryClient]);

  const scan = useMutation({
    mutationFn: api.requestLibraryScan,
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: libraryStatusQueryKey }),
  });

  const total = data?.total ?? 0;
  const lastPage = Math.max(0, Math.ceil(total / PAGE_SIZE) - 1);

  return (
    <div className="grid-bg min-h-full">
      <div className="mx-auto max-w-screen-2xl space-y-4 p-6 pb-24">
        <header className="flex flex-wrap items-baseline justify-between gap-2">
          <div className="flex items-center gap-2">
            <Disc className="h-5 w-5 text-accent" />
            <h1 className="text-xl font-bold tracking-tight text-neutral-100">
              Collection
            </h1>
            <span className="text-2xs uppercase tracking-wider text-neutral-500">
              NAS library · {total} tracks
              {q && <span className="text-accent"> · "{q}"</span>}
            </span>
          </div>
          <ScanStatusLine
            status={status}
            onScan={() => scan.mutate()}
            scanning={scan.isPending}
          />
        </header>

        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 rounded bg-surface-input px-2 py-1.5">
            <Search className="h-4 w-4 text-neutral-500" />
            <input
              aria-label="Search collection"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Artist, title or file"
              className="w-64 bg-transparent text-sm text-neutral-100 outline-none placeholder:text-neutral-600"
            />
            {search && (
              <button type="button" aria-label="Clear search" onClick={() => setSearch("")}>
                <X className="h-3.5 w-3.5 text-neutral-500" />
              </button>
            )}
          </label>
          <select
            aria-label="Genre"
            value={genre}
            onChange={(e) => setGenre(e.target.value)}
            className="rounded bg-surface-input px-2 py-1.5 text-sm text-neutral-100"
          >
            <option value="">All genres</option>
            {(genres ?? []).map((g) => (
              <option key={g.genre} value={g.genre}>
                {g.genre} ({g.count})
              </option>
            ))}
          </select>
        </div>

        <TrackFilterBar value={filters} onChange={setFilters} />

        <CollectionTable
          tracks={data?.items ?? []}
          loading={isPending}
          error={isError}
          playingId={playing?.id ?? null}
          onPlay={setPlaying}
        />

        {total > PAGE_SIZE && (
          <div className="flex items-center justify-end gap-3 text-xs text-neutral-400">
            <button
              type="button"
              disabled={page === 0}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
              className="rounded px-2 py-1 hover:bg-surface-hover disabled:opacity-30"
            >
              Previous
            </button>
            <span>
              {page * PAGE_SIZE + 1}–{Math.min(total, (page + 1) * PAGE_SIZE)} of {total}
            </span>
            <button
              type="button"
              disabled={page >= lastPage}
              onClick={() => setPage((p) => Math.min(lastPage, p + 1))}
              className="rounded px-2 py-1 hover:bg-surface-hover disabled:opacity-30"
            >
              Next
            </button>
          </div>
        )}
      </div>

      {playing && <PreviewBar track={playing} onClose={() => setPlaying(null)} />}
    </div>
  );
}

function ScanStatusLine({
  status,
  onScan,
  scanning,
}: {
  status?: LibraryScanStatus;
  onScan: () => void;
  scanning: boolean;
}) {
  const busy = status?.state === "bezig";
  let text = "Not scanned yet";
  if (busy) text = `Scanning… ${status?.message ?? ""}`;
  else if (status?.state === "fout") text = `Scan failed: ${status.message ?? "unknown"}`;
  else if (status?.finished_at)
    text = `Last scan ${new Date(status.finished_at).toLocaleString()}`;
  const keys = status ? keyProgress(status) : null;
  return (
    <div className="flex items-center gap-3 text-2xs text-neutral-500">
      <span className={status?.state === "fout" ? "text-signal-warn" : undefined}>{text}</span>
      {keys && <span title="Camelot keys: from file tags / measured / still to measure">{keys}</span>}
      <button
        type="button"
        onClick={onScan}
        disabled={busy || scanning}
        className="flex items-center gap-1 rounded bg-surface-input px-2 py-1 text-neutral-300 hover:bg-surface-hover disabled:opacity-40"
      >
        <Refresh className="h-3.5 w-3.5" /> Scan now
      </button>
    </div>
  );
}

export function CollectionTable({
  tracks,
  loading,
  error,
  playingId,
  onPlay,
}: {
  tracks: LibraryTrack[];
  loading: boolean;
  error?: boolean;
  playingId: string | null;
  onPlay: (t: LibraryTrack) => void;
}) {
  if (loading) {
    return <div className="panel rounded-md p-8 text-center text-sm text-neutral-500">Loading…</div>;
  }
  if (error) {
    return (
      <div className="panel rounded-md p-8 text-center text-sm text-signal-warn">
        Could not load the collection.
      </div>
    );
  }
  if (!tracks.length) {
    return (
      <div className="panel rounded-md p-8 text-center text-sm text-neutral-500">
        No tracks match these filters
      </div>
    );
  }
  return (
    <div className="panel overflow-hidden rounded-md">
      <table className="w-full">
        <thead>
          <tr className="border-b border-surface-border bg-surface-input text-label">
            <th className="w-10 px-3 py-2" />
            <th className="w-24 px-3 py-2 text-left">BPM · KEY</th>
            <th className="px-3 py-2 text-left">ARTIST</th>
            <th className="px-3 py-2 text-left">TITLE</th>
            <th className="px-3 py-2 text-left">GENRE</th>
            <th className="w-20 px-3 py-2 text-left">FMT</th>
            <th className="w-16 px-3 py-2 text-left">TIME</th>
          </tr>
        </thead>
        <tbody>
          {tracks.map((t) => (
            <tr
              key={t.id}
              className={
                "border-b border-surface-border/50 last:border-0 " +
                (t.id === playingId ? "bg-accent/10" : "hover-row")
              }
            >
              <td className="px-3 py-2">
                <button
                  type="button"
                  aria-label={`Play ${t.artist} - ${t.title}`}
                  onClick={() => onPlay(t)}
                  className="text-neutral-400 hover:text-accent"
                >
                  <PlayCircle className="h-5 w-5" />
                </button>
              </td>
              <td className="px-3 py-2">
                <span className="inline-flex items-center gap-1">
                  <KeyBpmBadge bpm={t.bpm} camelotKey={t.camelot_key} />
                  {t.key_source === "analysis" && (
                    <span
                      className="text-2xs text-neutral-500"
                      title="Key measured by the DJ tool (no key tag in the file)"
                    >
                      ~
                    </span>
                  )}
                </span>
              </td>
              <td className="px-3 py-2 text-sm text-neutral-300">{t.artist || "—"}</td>
              <td className="px-3 py-2 text-sm font-medium text-neutral-100">{t.title}</td>
              <td className="px-3 py-2 text-xs text-neutral-400">{t.folder_genre ?? "—"}</td>
              <td className="px-3 py-2 font-mono text-2xs text-neutral-400">{formatFormat(t)}</td>
              <td className="px-3 py-2 font-mono text-xs text-neutral-400">{formatDuration(t.duration_ms)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function PreviewBar({ track, onClose }: { track: LibraryTrack; onClose: () => void }) {
  return (
    <div className="fixed inset-x-0 bottom-0 z-30 border-t border-surface-border bg-surface-panel/95 backdrop-blur">
      <div className="mx-auto flex max-w-screen-2xl items-center gap-4 px-6 py-3">
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-semibold text-neutral-100">{track.title}</div>
          <div className="truncate text-xs text-neutral-400">{track.artist || track.rel_path}</div>
        </div>
        <KeyBpmBadge bpm={track.bpm} camelotKey={track.camelot_key} size="md" />
        <audio
          key={track.id}
          src={api.libraryAudioUrl(track.id)}
          controls
          autoPlay
          className="h-8 w-96 max-w-full"
        />
        <button type="button" aria-label="Close player" onClick={onClose}>
          <X className="h-4 w-4 text-neutral-400 hover:text-neutral-100" />
        </button>
      </div>
    </div>
  );
}

export function keyProgress(s: LibraryScanStatus): string | null {
  const known = s.key_from_tag + s.key_from_analysis;
  if (!s.total_tracks) return null;
  const parts = [`Keys ${known}/${s.total_tracks}`];
  if (s.key_from_analysis) parts.push(`${s.key_from_analysis} measured`);
  if (s.key_todo) parts.push(`${s.key_todo} to measure`);
  if (s.key_failed) parts.push(`${s.key_failed} failed`);
  return parts.join(" · ");
}

function formatDuration(ms: number | null): string {
  if (!ms || ms <= 0) return "—";
  const total = Math.floor(ms / 1000);
  return `${Math.floor(total / 60)}:${(total % 60).toString().padStart(2, "0")}`;
}

function formatFormat(t: LibraryTrack): string {
  if (t.codec === "mp3") return t.bitrate_kbps ? `MP3 ${t.bitrate_kbps}` : "MP3";
  return t.codec.toUpperCase();
}

function useDebouncedValue<T>(value: T, ms: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return debounced;
}
