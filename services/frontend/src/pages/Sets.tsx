// Sets — set builder (Chain 14). Build an ordered set from NAS library
// tracks. The DJ picks every track; the suggestion list only applies fixed
// mixing rules (neighbouring Camelot key, tempo within a tolerance, same
// genre folder) to the last track of the set.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import {
  ApiError,
  api,
  libraryGenresQueryKey,
  setQueryKey,
  setSuggestionsQueryKey,
  setsQueryKey,
  wantedQueryKey,
} from "@/api/client";
import type { LibraryTrack, RekordboxImportResult, SetDetail, SetTransition } from "@/api/types";
import { PreviewBar } from "@/pages/Collection";
import {
  ChevronDown,
  ChevronUp,
  Download,
  ListMusic,
  PlayCircle,
  Plus,
  Search,
  X,
} from "@/shared/icons";
import { KeyBpmBadge } from "@/shared/KeyBpmBadge";

export function Sets() {
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
  const [playing, setPlaying] = useState<LibraryTrack | null>(null);

  const { data: sets } = useQuery({ queryKey: setsQueryKey, queryFn: api.listSets });

  // Select the most recent set once the list arrives.
  useEffect(() => {
    if (!selected && sets && sets.length) setSelected(sets[0].id);
  }, [sets, selected]);

  const create = useMutation({
    mutationFn: (name: string) => api.createSet(name),
    onSuccess: (s) => {
      setNewName("");
      setSelected(s.id);
      queryClient.invalidateQueries({ queryKey: setsQueryKey });
    },
  });

  return (
    <div className="grid-bg min-h-full">
      <div className="mx-auto flex max-w-screen-2xl gap-6 p-6 pb-24">
        <aside className="w-64 shrink-0 space-y-3">
          <div className="flex items-center gap-2">
            <ListMusic className="h-5 w-5 text-accent" />
            <h1 className="text-xl font-bold tracking-tight text-neutral-100">Sets</h1>
          </div>
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (newName.trim()) create.mutate(newName.trim());
            }}
          >
            <input
              aria-label="New set name"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="New set"
              className="min-w-0 flex-1 rounded bg-surface-input px-2 py-1.5 text-sm text-neutral-100 outline-none"
            />
            <button
              type="submit"
              aria-label="Create set"
              className="rounded bg-accent/20 px-2 text-accent hover:bg-accent/30"
            >
              <Plus className="h-4 w-4" />
            </button>
          </form>
          <ul className="space-y-1">
            {(sets ?? []).map((s) => (
              <li key={s.id}>
                <button
                  type="button"
                  onClick={() => setSelected(s.id)}
                  className={
                    "w-full rounded px-3 py-2 text-left " +
                    (s.id === selected ? "bg-accent/15 text-neutral-100" : "text-neutral-400 hover:bg-surface-hover")
                  }
                >
                  <div className="flex items-center gap-1">
                    <span className="truncate text-sm font-medium">{s.name}</span>
                    {s.source === "rekordbox" && (
                      <span title="Imported from Rekordbox" className="shrink-0 rounded bg-white/5 px-1 text-2xs text-neutral-400">
                        RB
                      </span>
                    )}
                  </div>
                  <div className="text-2xs text-neutral-500">
                    {s.track_count} tracks · {formatDuration(s.duration_ms)}
                  </div>
                </button>
              </li>
            ))}
            {sets && !sets.length && (
              <li className="px-3 text-xs text-neutral-500">No sets yet — create one above.</li>
            )}
            {sets && sets.length > 0 && (
              <li className="pt-2">
                <a
                  href={api.allSetsRekordboxUrl()}
                  download
                  className="flex items-center gap-2 rounded px-3 py-2 text-xs text-neutral-400 hover:bg-surface-hover hover:text-neutral-100"
                >
                  <Download className="h-4 w-4" />
                  All sets → Rekordbox XML
                </a>
                <RekordboxHelp />
              </li>
            )}
          </ul>
          <RekordboxImport onImported={(firstSetId) => {
            queryClient.invalidateQueries({ queryKey: setsQueryKey });
            queryClient.invalidateQueries({ queryKey: ["sets"] });
            queryClient.invalidateQueries({ queryKey: wantedQueryKey });
            if (firstSetId) setSelected(firstSetId);
          }} />
        </aside>

        <main className="min-w-0 flex-1">
          {selected ? (
            <SetEditor setId={selected} onPlay={setPlaying} onDeleted={() => setSelected(null)} />
          ) : (
            <div className="panel rounded-md p-8 text-center text-sm text-neutral-500">
              Create or pick a set
            </div>
          )}
        </main>
      </div>
      {playing && <PreviewBar track={playing} onClose={() => setPlaying(null)} />}
    </div>
  );
}

function SetEditor({
  setId,
  onPlay,
  onDeleted,
}: {
  setId: string;
  onPlay: (t: LibraryTrack) => void;
  onDeleted: () => void;
}) {
  const queryClient = useQueryClient();
  const { data: set } = useQuery({ queryKey: setQueryKey(setId), queryFn: () => api.getSet(setId) });

  const save = useMutation({
    mutationFn: (ids: string[]) => api.putSetTracks(setId, ids),
    onSuccess: (s: SetDetail) => {
      queryClient.setQueryData(setQueryKey(setId), s);
      queryClient.invalidateQueries({ queryKey: setsQueryKey });
      queryClient.invalidateQueries({ queryKey: setSuggestionsQueryKey(setId) });
    },
  });
  const remove = useMutation({
    mutationFn: () => api.deleteSet(setId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: setsQueryKey });
      onDeleted();
    },
  });

  if (!set) return <div className="panel rounded-md p-8 text-center text-sm text-neutral-500">Loading…</div>;

  const ids = set.tracks.map((t) => t.track.id);
  const move = (i: number, d: -1 | 1) => {
    const j = i + d;
    if (j < 0 || j >= ids.length) return;
    const next = [...ids];
    [next[i], next[j]] = [next[j], next[i]];
    save.mutate(next);
  };
  const add = (id: string) => {
    if (!ids.includes(id)) save.mutate([...ids, id]);
  };

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h2 className="text-lg font-bold text-neutral-100">{set.name}</h2>
          <div className="text-2xs uppercase tracking-wider text-neutral-500">
            {set.tracks.length} tracks · {formatDuration(set.duration_ms)}
          </div>
        </div>
        <div className="flex items-center gap-1">
          <a
            href={api.setRekordboxUrl(set.id)}
            download
            className="flex items-center gap-1 rounded px-2 py-1 text-xs text-neutral-400 hover:bg-surface-hover hover:text-neutral-100"
          >
            <Download className="h-4 w-4" />
            Rekordbox XML
          </a>
          <button
            type="button"
            onClick={() => {
              if (window.confirm(`Delete set "${set.name}"?`)) remove.mutate();
            }}
            className="rounded px-2 py-1 text-xs text-neutral-500 hover:bg-surface-hover hover:text-signal-warn"
          >
            Delete set
          </button>
        </div>
      </header>

      <div className="panel overflow-hidden rounded-md">
        {set.tracks.length === 0 && (
          <div className="p-6 text-center text-sm text-neutral-500">
            Empty set — add a first track with the search below.
          </div>
        )}
        <ol>
          {set.tracks.map((row, i) => (
            <li key={`${row.track.id}-${i}`}>
              {row.transition && <TransitionChip t={row.transition} />}
              <div className="flex items-center gap-3 border-b border-surface-border/50 px-3 py-2">
                <span className="w-6 text-right font-mono text-xs text-neutral-500">{i + 1}</span>
                <button type="button" aria-label={`Play ${row.track.title}`} onClick={() => onPlay(row.track)}>
                  <PlayCircle className="h-5 w-5 text-neutral-400 hover:text-accent" />
                </button>
                <KeyBpmBadge bpm={row.track.bpm} camelotKey={row.track.camelot_key} />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium text-neutral-100">{row.track.title}</div>
                  <div className="truncate text-xs text-neutral-400">
                    {row.track.artist || "—"} · {row.track.folder_genre ?? "—"}
                  </div>
                </div>
                <span className="font-mono text-xs text-neutral-500">{formatDuration(row.track.duration_ms)}</span>
                <button type="button" aria-label="Move up" disabled={i === 0} onClick={() => move(i, -1)}
                  className="text-neutral-500 hover:text-neutral-100 disabled:opacity-20">
                  <ChevronUp className="h-4 w-4" />
                </button>
                <button type="button" aria-label="Move down" disabled={i === ids.length - 1} onClick={() => move(i, 1)}
                  className="text-neutral-500 hover:text-neutral-100 disabled:opacity-20">
                  <ChevronDown className="h-4 w-4" />
                </button>
                <button type="button" aria-label={`Remove ${row.track.title}`}
                  onClick={() => save.mutate(ids.filter((_, k) => k !== i))}
                  className="text-neutral-500 hover:text-signal-warn">
                  <X className="h-4 w-4" />
                </button>
              </div>
            </li>
          ))}
        </ol>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Suggestions setId={setId} hasTracks={set.tracks.length > 0} onAdd={add} onPlay={onPlay} />
        <AddSearch exclude={ids} onAdd={add} onPlay={onPlay} />
      </div>
    </div>
  );
}

function Suggestions({
  setId,
  hasTracks,
  onAdd,
  onPlay,
}: {
  setId: string;
  hasTracks: boolean;
  onAdd: (id: string) => void;
  onPlay: (t: LibraryTrack) => void;
}) {
  const [genre, setGenre] = useState("");
  const [tolerance, setTolerance] = useState(6);
  const { data: genres } = useQuery({ queryKey: libraryGenresQueryKey, queryFn: api.listLibraryGenres });
  const { data, isPending } = useQuery({
    queryKey: [...setSuggestionsQueryKey(setId), genre, tolerance],
    queryFn: () => api.getSetSuggestions(setId, { genre: genre || undefined, tolerancePct: tolerance }),
    enabled: hasTracks,
  });

  return (
    <section className="panel space-y-2 rounded-md p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-label">NEXT TRACK SUGGESTIONS</h3>
        <div className="flex gap-2">
          <select aria-label="Suggestion genre" value={genre} onChange={(e) => setGenre(e.target.value)}
            className="rounded bg-surface-input px-2 py-1 text-xs text-neutral-100">
            <option value="">All genres</option>
            {(genres ?? []).map((g) => (
              <option key={g.genre} value={g.genre}>{g.genre}</option>
            ))}
          </select>
          <select aria-label="BPM tolerance" value={tolerance} onChange={(e) => setTolerance(Number(e.target.value))}
            className="rounded bg-surface-input px-2 py-1 text-xs text-neutral-100">
            {[3, 6, 8, 10].map((t) => (
              <option key={t} value={t}>±{t}% BPM</option>
            ))}
          </select>
        </div>
      </div>
      {!hasTracks && <p className="text-xs text-neutral-500">Add a first track to get suggestions.</p>}
      {hasTracks && isPending && <p className="text-xs text-neutral-500">Loading…</p>}
      {hasTracks && data && !data.length && (
        <p className="text-xs text-neutral-500">Nothing in the library fits the last track with these settings.</p>
      )}
      <ul className="max-h-[28rem] space-y-1 overflow-y-auto">
        {(data ?? []).map((s) => (
          <li key={s.track.id} className="flex items-center gap-2 rounded px-2 py-1.5 hover-row">
            <button type="button" aria-label={`Play ${s.track.title}`} onClick={() => onPlay(s.track)}>
              <PlayCircle className="h-4 w-4 text-neutral-400 hover:text-accent" />
            </button>
            <KeyBpmBadge bpm={s.track.bpm} camelotKey={s.track.camelot_key} />
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm text-neutral-100">{s.track.title}</div>
              <div className="truncate text-2xs text-neutral-500">{s.track.artist || "—"}</div>
            </div>
            <TransitionText t={s.transition} />
            <button type="button" aria-label={`Add ${s.track.title}`} onClick={() => onAdd(s.track.id)}
              className="rounded bg-accent/20 p-1 text-accent hover:bg-accent/30">
              <Plus className="h-3.5 w-3.5" />
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function AddSearch({
  exclude,
  onAdd,
  onPlay,
}: {
  exclude: string[];
  onAdd: (id: string) => void;
  onPlay: (t: LibraryTrack) => void;
}) {
  const [q, setQ] = useState("");
  const query = useDebounced(q.trim(), 200);
  const { data } = useQuery({
    queryKey: ["library", "set-search", query],
    queryFn: () => api.listLibrary({ q: query, limit: 15 }),
    enabled: query.length >= 2,
  });
  const items = (data?.items ?? []).filter((t) => !exclude.includes(t.id));
  return (
    <section className="panel space-y-2 rounded-md p-3">
      <h3 className="text-label">ADD FROM COLLECTION</h3>
      <label className="flex items-center gap-2 rounded bg-surface-input px-2 py-1.5">
        <Search className="h-4 w-4 text-neutral-500" />
        <input aria-label="Search tracks to add" value={q} onChange={(e) => setQ(e.target.value)}
          placeholder="Artist or title" className="w-full bg-transparent text-sm text-neutral-100 outline-none" />
      </label>
      <ul className="max-h-[28rem] space-y-1 overflow-y-auto">
        {items.map((t) => (
          <li key={t.id} className="flex items-center gap-2 rounded px-2 py-1.5 hover-row">
            <button type="button" aria-label={`Play ${t.title}`} onClick={() => onPlay(t)}>
              <PlayCircle className="h-4 w-4 text-neutral-400 hover:text-accent" />
            </button>
            <KeyBpmBadge bpm={t.bpm} camelotKey={t.camelot_key} />
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm text-neutral-100">{t.title}</div>
              <div className="truncate text-2xs text-neutral-500">{t.artist || "—"} · {t.folder_genre ?? "—"}</div>
            </div>
            <button type="button" aria-label={`Add ${t.title}`} onClick={() => onAdd(t.id)}
              className="rounded bg-accent/20 p-1 text-accent hover:bg-accent/30">
              <Plus className="h-3.5 w-3.5" />
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

const RELATION_LABEL: Record<string, string> = {
  same: "same key",
  adjacent: "±1",
  relative: "relative",
  energy: "+2 energy",
};

export function transitionText(t: SetTransition): string {
  const key = t.key_relation ? RELATION_LABEL[t.key_relation] : t.key_unknown ? "key ?" : "key clash";
  const bpm =
    t.bpm_delta_pct == null
      ? "bpm ?"
      : `${t.bpm_delta_pct > 0 ? "+" : ""}${t.bpm_delta_pct.toFixed(1)}%${t.halftime ? " (½×)" : ""}`;
  return `${key} · ${bpm}`;
}

function TransitionText({ t }: { t: SetTransition }) {
  return <span className="whitespace-nowrap font-mono text-2xs text-neutral-500">{transitionText(t)}</span>;
}

function TransitionChip({ t }: { t: SetTransition }) {
  const clash = !t.key_relation && !t.key_unknown;
  const far = t.bpm_delta_pct != null && Math.abs(t.bpm_delta_pct) > 6;
  const tone = clash || far ? "text-signal-warn" : t.key_relation ? "text-accent" : "text-neutral-500";
  return (
    <div className={`border-b border-surface-border/30 bg-surface-input/40 px-12 py-0.5 font-mono text-2xs ${tone}`}>
      ↓ {transitionText(t)}
    </div>
  );
}

function formatDuration(ms: number | null): string {
  if (!ms || ms <= 0) return "0:00";
  const total = Math.floor(ms / 1000);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = (total % 60).toString().padStart(2, "0");
  return h ? `${h}:${m.toString().padStart(2, "0")}:${s}` : `${m}:${s}`;
}

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setV(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return v;
}


// Chain 15: how to load the exported file in Rekordbox. Paths in the file
// point at the NAS share on the laptop (default M:/bibliotheek).
function RekordboxHelp() {
  return (
    <details className="px-3 pt-1 text-2xs text-neutral-500">
      <summary className="cursor-pointer select-none hover:text-neutral-300">How to load in Rekordbox</summary>
      <ol className="mt-1 list-decimal space-y-1 pl-4">
        <li>Save the file somewhere fixed and overwrite it on every export.</li>
        <li>Rekordbox → Preferences → Advanced → Database → rekordbox xml → Imported Library: pick the file.</li>
        <li>Preferences → View → Layout: tick “rekordbox xml”.</li>
        <li>In the tree: rekordbox xml → DJ-tool sets → right-click a set → Import Playlist.</li>
      </ol>
      <p className="mt-1">Tracks point at M:/bibliotheek, so the NAS drive must be mapped as M:.</p>
    </details>
  );
}


// Chain 17: Rekordbox playlists → sets. The XML from Rekordbox's
// "File → Export Collection in xml format" goes to the api as-is; tracks
// are matched to the NAS library by location, then by artist and title.
function RekordboxImport({ onImported }: { onImported: (firstSetId: string | null) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [toWanted, setToWanted] = useState(false);
  const run = useMutation({
    mutationFn: () => api.importRekordbox(file as File, toWanted),
    onSuccess: (r) => onImported(r.playlists.find((p) => p.set_id)?.set_id ?? null),
  });
  const r = run.data;

  return (
    <section className="space-y-2 border-t border-white/5 pt-3">
      <h2 className="px-1 text-xs font-semibold uppercase tracking-wider text-neutral-400">Import from Rekordbox</h2>
      <p className="px-1 text-2xs text-neutral-500">
        In Rekordbox: File → Export Collection in xml format. Every playlist becomes a set; importing again
        replaces those sets.
      </p>
      <input
        type="file"
        accept=".xml,application/xml,text/xml"
        aria-label="Rekordbox XML file"
        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        className="block w-full text-2xs text-neutral-400 file:mr-2 file:rounded file:border-0 file:bg-surface-input file:px-2 file:py-1 file:text-neutral-200"
      />
      <label className="flex items-start gap-2 px-1 text-2xs text-neutral-400">
        <input type="checkbox" checked={toWanted} onChange={(e) => setToWanted(e.target.checked)} />
        Put tracks that are not on the NAS on the Wanted list
      </label>
      <button
        type="button"
        disabled={!file || run.isPending}
        onClick={() => run.mutate()}
        className="w-full rounded bg-accent/20 px-2 py-1.5 text-xs text-accent hover:bg-accent/30 disabled:opacity-40"
      >
        {run.isPending ? "Importing…" : "Import playlists"}
      </button>
      {run.error && (
        <p role="alert" className="px-1 text-2xs text-signal-stop">
          {run.error instanceof ApiError ? run.error.detail : String(run.error)}
        </p>
      )}
      {r && <ImportSummary result={r} />}
    </section>
  );
}

export function importSummaryText(r: RekordboxImportResult): string {
  const sets = r.playlists.filter((p) => p.set_id).length;
  const parts = [
    `${r.playlists.length} playlists → ${sets} sets`,
    `${r.tracks_matched} of ${r.tracks_total} tracks found on the NAS`,
  ];
  if (r.wanted_added) parts.push(`${r.wanted_added} added to Wanted`);
  return parts.join(" · ");
}

function ImportSummary({ result }: { result: RekordboxImportResult }) {
  const truncated = result.playlists.filter((p) => p.truncated);
  return (
    <div role="status" className="space-y-1 px-1 text-2xs text-neutral-400">
      <p className="text-neutral-200">{importSummaryText(result)}</p>
      {truncated.length > 0 && (
        <p className="text-signal-warn">
          Cut off at 1000 tracks: {truncated.map((p) => p.name).join(", ")}
        </p>
      )}
      {result.missing_total > 0 && (
        <details>
          <summary className="cursor-pointer select-none hover:text-neutral-200">
            {result.missing_total} not on the NAS
          </summary>
          <ul className="mt-1 max-h-64 space-y-1 overflow-auto">
            {result.missing.map((m, i) => (
              <li key={i}>
                <div className="text-neutral-300">
                  {m.artist || "?"} – {m.title || "?"}
                </div>
                <div className="truncate text-neutral-600" title={m.location}>
                  {m.location}
                </div>
              </li>
            ))}
            {result.missing_total > result.missing.length && (
              <li className="text-neutral-600">… and {result.missing_total - result.missing.length} more</li>
            )}
          </ul>
          <p className="mt-1">Have these files? Put them in M:\inkomend; the sorter adds them to the library.</p>
        </details>
      )}
    </div>
  );
}
