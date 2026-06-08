// Library — single page with bucket tabs at the top + TrackTable below.
// The bucket tab determines which slice of tracks shows; optional playlist
// filter narrows further. Search box does case-insensitive artist/title.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import {
  api,
  playlistsQueryKey,
  trackQueryKey,
} from "@/api/client";
import {
  BUCKETS,
  BUCKET_LABELS,
  type Bucket,
  type TrackSummary,
} from "@/api/types";
import { Library as LibraryIcon, Search, X } from "@/shared/icons";
import { StatusDot } from "@/shared/Pill";
import { RetryButton } from "@/shared/RetryButton";
import { bucketTone } from "@/shared/statusTone";
import { TrackTable } from "@/shared/TrackTable";
import {
  TrackFilterBar,
  filtersToApiExtras,
} from "@/shared/TrackFilterBar";
import { useUiStore } from "@/store/ui";

const RETRYABLE_STATUSES = new Set(["rejected", "failed_review", "downloading"]);

const ALL_PLAYLISTS = "__all__";

// Wait this long after the last keystroke before firing a search query.
// 200ms feels instant but still saves a query per typed character.
const SEARCH_DEBOUNCE_MS = 200;

export function Library() {
  const activeBucket = useUiStore((s) => s.activeBucket);
  const setActiveBucket = useUiStore((s) => s.setActiveBucket);
  const playlistFilter = useUiStore((s) => s.libraryPlaylistFilter);
  const setPlaylistFilter = useUiStore((s) => s.setLibraryPlaylistFilter);
  const search = useUiStore((s) => s.librarySearch);
  const setSearch = useUiStore((s) => s.setLibrarySearch);
  const filters = useUiStore((s) => s.libraryFilters);
  const setFilters = useUiStore((s) => s.setLibraryFilters);

  const debouncedSearch = useDebouncedValue(search, SEARCH_DEBOUNCE_MS);
  const trimmed = debouncedSearch.trim();
  const queryStr = trimmed.length > 0 ? trimmed : undefined;

  const filterId = playlistFilter ?? undefined;
  const extras = filtersToApiExtras(filters);
  const { data, isPending } = useQuery({
    queryKey: [
      ...trackQueryKey(activeBucket),
      filterId ?? "all",
      queryStr ?? "",
      extras,
    ],
    queryFn: () =>
      api.listTracks(activeBucket, 200, filterId, queryStr, extras),
  });

  const rows = (data?.items ?? []).map((t: TrackSummary) => ({
    id: t.id,
    artist: t.artist,
    title: t.title,
    status: t.status,
    duration_ms: t.duration_ms,
    created_at: t.created_at,
    bpm: t.bpm,
    camelot_key: t.camelot_key,
  }));

  return (
    <div className="grid-bg min-h-full">
      <div className="mx-auto max-w-screen-2xl space-y-4 p-6">
        <header className="flex flex-wrap items-baseline justify-between gap-2">
          <div className="flex items-center gap-2">
            <LibraryIcon className="h-5 w-5 text-accent" />
            <h1 className="text-xl font-bold tracking-tight text-neutral-100">
              Library
            </h1>
          </div>
          <span className="text-2xs uppercase tracking-wider text-neutral-500">
            {BUCKET_LABELS[activeBucket]} · {data?.total ?? 0} tracks
            {queryStr && <span className="text-accent"> · "{queryStr}"</span>}
          </span>
        </header>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <BucketTabs
            active={activeBucket}
            onChange={setActiveBucket}
            playlistFilter={playlistFilter}
            search={queryStr}
            extras={extras}
          />
          <div className="flex items-center gap-3">
            <SearchBox value={search} onChange={setSearch} />
            <PlaylistFilter
              value={playlistFilter}
              onChange={setPlaylistFilter}
            />
          </div>
        </div>

        <TrackFilterBar value={filters} onChange={setFilters} />

        <TrackTable
          tracks={rows}
          loading={isPending}
          empty={
            queryStr
              ? `No matches for "${queryStr}" in ${BUCKET_LABELS[activeBucket]}`
              : playlistFilter
                ? `No ${BUCKET_LABELS[activeBucket]} tracks in this playlist`
                : `No tracks in ${BUCKET_LABELS[activeBucket]}`
          }
          onRowClick={(t) => useUiStore.getState().openTrack(t.id)}
          renderActions={
            activeBucket === "failed" || activeBucket === "in_progress"
              ? (t) =>
                  RETRYABLE_STATUSES.has(t.status) ? (
                    <RetryButton trackId={t.id} />
                  ) : null
              : undefined
          }
        />
      </div>
    </div>
  );
}

function useDebouncedValue<T>(value: T, ms: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return debounced;
}

function SearchBox({
  value,
  onChange,
}: {
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <div className="relative flex items-center">
      <Search className="absolute left-2 h-3.5 w-3.5 text-neutral-500" />
      <input
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="Search artist or title…"
        className="w-56 rounded border border-surface-border bg-surface-input pl-7 pr-7 py-1 text-xs text-neutral-200 placeholder-neutral-600 focus:border-accent focus:outline-none"
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="Clear search"
          className="absolute right-1 rounded p-0.5 text-neutral-500 hover:text-neutral-200"
        >
          <X className="h-3 w-3" />
        </button>
      )}
    </div>
  );
}

function BucketTabs({
  active,
  onChange,
  playlistFilter,
  search,
  extras,
}: {
  active: Bucket;
  onChange: (b: Bucket) => void;
  playlistFilter: string | null;
  search: string | undefined;
  extras: ReturnType<typeof filtersToApiExtras>;
}) {
  return (
    <div className="flex gap-1 overflow-x-auto">
      {BUCKETS.map((b) => (
        <BucketTab
          key={b}
          bucket={b}
          isActive={b === active}
          onClick={() => onChange(b)}
          playlistFilter={playlistFilter}
          search={search}
          extras={extras}
        />
      ))}
    </div>
  );
}

function BucketTab({
  bucket,
  isActive,
  onClick,
  playlistFilter,
  search,
  extras,
}: {
  bucket: Bucket;
  isActive: boolean;
  onClick: () => void;
  playlistFilter: string | null;
  search: string | undefined;
  extras: ReturnType<typeof filtersToApiExtras>;
}) {
  const filterId = playlistFilter ?? undefined;
  const { data } = useQuery({
    queryKey: [
      ...trackQueryKey(bucket),
      filterId ?? "all",
      search ?? "",
      extras,
      "count",
    ],
    queryFn: () => api.listTracks(bucket, 1, filterId, search, extras),
  });
  return (
    <button
      type="button"
      onClick={onClick}
      className={
        "inline-flex items-center gap-2 rounded-md border px-3 py-1.5 text-xs font-semibold transition " +
        (isActive
          ? "border-accent/40 bg-accent/15 text-accent"
          : "border-surface-border bg-surface-card text-neutral-400 hover:border-neutral-700 hover:text-neutral-100")
      }
    >
      <StatusDot tone={bucketTone(bucket)} />
      <span>{BUCKET_LABELS[bucket]}</span>
      <span className="font-mono text-2xs opacity-70">{data?.total ?? 0}</span>
    </button>
  );
}

function PlaylistFilter({
  value,
  onChange,
}: {
  value: string | null;
  onChange: (v: string | null) => void;
}) {
  const { data } = useQuery({
    queryKey: playlistsQueryKey,
    queryFn: () => api.listPlaylists(),
  });
  const playlists = useMemo(() => data?.items ?? [], [data]);
  return (
    <label className="flex items-center gap-2 text-2xs uppercase tracking-wider text-neutral-500">
      <span>Playlist</span>
      <select
        value={value ?? ALL_PLAYLISTS}
        onChange={(e) =>
          onChange(e.target.value === ALL_PLAYLISTS ? null : e.target.value)
        }
        className="rounded border border-surface-border bg-surface-input px-2 py-1 text-xs text-neutral-200 focus:border-accent focus:outline-none"
      >
        <option value={ALL_PLAYLISTS}>All playlists</option>
        {playlists.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
    </label>
  );
}
