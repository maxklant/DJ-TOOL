// Wanted — manual download queue (Chain 16). Tracks Max gets himself: the
// page only offers store search links and keeps the list. Once a file lands
// in the NAS library (via M:\inkomend and the sorter), the library-scanner
// ticks the entry off as "found".
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ApiError, api, wantedQueryKey } from "@/api/client";
import type { WantedItem, WantedStatus } from "@/api/types";
import { Check, Download, Plus, X } from "@/shared/icons";

type Filter = WantedStatus | "all";

const FILTERS: { id: Filter; label: string }[] = [
  { id: "wanted", label: "Wanted" },
  { id: "found", label: "Found" },
  { id: "dropped", label: "Dropped" },
  { id: "all", label: "All" },
];

export function countByStatus(items: WantedItem[]): Record<WantedStatus, number> {
  const out: Record<WantedStatus, number> = { wanted: 0, found: 0, dropped: 0 };
  for (const i of items) out[i.status] += 1;
  return out;
}

export function Wanted() {
  const qc = useQueryClient();
  const [filter, setFilter] = useState<Filter>("wanted");
  const [notice, setNotice] = useState<string | null>(null);
  const { data: items, isLoading } = useQuery({ queryKey: wantedQueryKey, queryFn: api.listWanted });

  const refresh = () => qc.invalidateQueries({ queryKey: wantedQueryKey });
  const importFailed = useMutation({
    mutationFn: api.importFailedWanted,
    onSuccess: (r) => {
      setNotice(`${r.added} failed pipeline tracks added${r.found ? `, ${r.found} already in the library` : ""}.`);
      refresh();
    },
  });
  const match = useMutation({
    mutationFn: api.matchWanted,
    onSuccess: (r) => {
      setNotice(r.found ? `${r.found} tracks found in the library.` : "Nothing new in the library yet.");
      refresh();
    },
  });

  const all = items ?? [];
  const counts = countByStatus(all);
  const shown = filter === "all" ? all : all.filter((i) => i.status === filter);

  return (
    <div className="grid-bg min-h-full">
      <div className="mx-auto max-w-screen-xl space-y-4 p-6 pb-24">
        <header className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Download className="h-5 w-5 text-accent" />
              <h1 className="text-xl font-bold tracking-tight text-neutral-100">Wanted</h1>
            </div>
            <p className="text-2xs uppercase tracking-wider text-neutral-500">
              {counts.wanted} to get · {counts.found} found
            </p>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => importFailed.mutate()}
              disabled={importFailed.isPending}
              className="rounded bg-surface-input px-3 py-1.5 text-xs text-neutral-300 hover:bg-surface-hover"
            >
              Import failed pipeline tracks
            </button>
            <button
              type="button"
              onClick={() => match.mutate()}
              disabled={match.isPending}
              className="rounded bg-surface-input px-3 py-1.5 text-xs text-neutral-300 hover:bg-surface-hover"
            >
              Check library now
            </button>
          </div>
        </header>

        {notice && (
          <div role="status" className="rounded bg-accent/10 px-3 py-2 text-xs text-neutral-200">
            {notice}
          </div>
        )}

        <AddForm onAdded={refresh} />

        <nav className="flex gap-1" aria-label="Filter">
          {FILTERS.map((f) => (
            <button
              key={f.id}
              type="button"
              onClick={() => setFilter(f.id)}
              aria-pressed={filter === f.id}
              className={
                "rounded px-3 py-1 text-xs " +
                (filter === f.id ? "bg-accent/15 text-neutral-100" : "text-neutral-500 hover:bg-surface-hover")
              }
            >
              {f.label}
              {f.id !== "all" && <span className="ml-1 text-neutral-500">{counts[f.id]}</span>}
            </button>
          ))}
        </nav>

        <div className="panel divide-y divide-white/5 overflow-hidden rounded-md">
          {isLoading && <div className="p-4 text-sm text-neutral-500">Loading…</div>}
          {!isLoading && shown.length === 0 && (
            <div className="p-4 text-sm text-neutral-500">
              {filter === "wanted" ? "Nothing on the list. Add a track above." : "Nothing here."}
            </div>
          )}
          {shown.map((item) => (
            <WantedRow key={item.id} item={item} onChanged={refresh} />
          ))}
        </div>

        <p className="text-2xs text-neutral-500">
          Downloaded something? Double-click <b>VERPLAATS DOWNLOADS NAAR NAS.cmd</b> in the homelab folder (or put the
          file in M:\inkomend). The sorter files it into the library and the next library scan ticks it off here.
        </p>
      </div>
    </div>
  );
}

function AddForm({ onAdded }: { onAdded: () => void }) {
  const [artist, setArtist] = useState("");
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [notes, setNotes] = useState("");
  const add = useMutation({
    mutationFn: () =>
      api.addWanted({ artist: artist.trim(), title: title.trim(), url: url.trim() || null, notes: notes.trim() || null }),
    onSuccess: () => {
      setArtist("");
      setTitle("");
      setUrl("");
      setNotes("");
      onAdded();
    },
  });
  const error =
    add.error instanceof ApiError
      ? add.error.status === 409
        ? "That track is already on the list."
        : add.error.detail
      : add.error
        ? String(add.error)
        : null;

  return (
    <form
      className="panel grid gap-2 rounded-md p-3 md:grid-cols-[1fr_1.4fr_1.2fr_1fr_auto]"
      onSubmit={(e) => {
        e.preventDefault();
        if (artist.trim() && title.trim()) add.mutate();
      }}
    >
      <Field label="Artist" value={artist} onChange={setArtist} placeholder="Fred again.." />
      <Field label="Title" value={title} onChange={setTitle} placeholder="Places to Be (Extended Mix)" />
      <Field label="Link (optional)" value={url} onChange={setUrl} placeholder="https://…" />
      <Field label="Notes (optional)" value={notes} onChange={setNotes} placeholder="free download" />
      <button
        type="submit"
        aria-label="Add to wanted list"
        disabled={add.isPending}
        className="flex items-center justify-center gap-1 rounded bg-accent/20 px-3 py-1.5 text-sm text-accent hover:bg-accent/30"
      >
        <Plus className="h-4 w-4" />
        Add
      </button>
      {error && <p className="text-xs text-signal-warn md:col-span-5">{error}</p>}
    </form>
  );
}

function Field(props: { label: string; value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <input
      aria-label={props.label}
      value={props.value}
      onChange={(e) => props.onChange(e.target.value)}
      placeholder={props.placeholder}
      className="min-w-0 rounded bg-surface-input px-2 py-1.5 text-sm text-neutral-100 outline-none"
    />
  );
}

function WantedRow({ item, onChanged }: { item: WantedItem; onChanged: () => void }) {
  const patch = useMutation({
    mutationFn: (status: WantedStatus) => api.patchWanted(item.id, { status }),
    onSuccess: onChanged,
  });
  const remove = useMutation({ mutationFn: () => api.deleteWanted(item.id), onSuccess: onChanged });
  const label = `${item.artist} – ${item.title}`;

  return (
    <div className="flex flex-wrap items-start gap-3 px-4 py-3">
      <div className="min-w-0 flex-1">
        <div className={"truncate text-sm " + (item.status === "dropped" ? "text-neutral-500 line-through" : "text-neutral-100")}>
          <span className="font-medium">{item.artist}</span> – {item.title}
          {item.origin === "pipeline" && (
            <span className="ml-2 rounded bg-white/5 px-1.5 py-0.5 text-2xs text-neutral-400">pipeline</span>
          )}
        </div>
        {item.notes && <div className="text-xs text-neutral-500">{item.notes}</div>}
        {item.status === "found" && (
          <div className="text-xs text-signal-go">
            {item.library_track ? `In library: ${item.library_track.rel_path}` : "Marked as found"}
          </div>
        )}
        {item.status === "wanted" && (
          <div className="mt-1 flex flex-wrap gap-1">
            {item.url && (
              <a
                href={item.url}
                target="_blank"
                rel="noopener noreferrer"
                className="rounded bg-accent/15 px-2 py-0.5 text-2xs text-accent hover:bg-accent/25"
              >
                Open link
              </a>
            )}
            {item.links.map((l) => (
              <a
                key={l.label}
                href={l.url}
                target="_blank"
                rel="noopener noreferrer"
                className="rounded bg-white/5 px-2 py-0.5 text-2xs text-neutral-300 hover:bg-white/10"
              >
                {l.label}
              </a>
            ))}
          </div>
        )}
      </div>
      <div className="flex items-center gap-1">
        {item.status === "wanted" ? (
          <>
            <button
              type="button"
              aria-label={`Mark found: ${label}`}
              title="Got it"
              onClick={() => patch.mutate("found")}
              className="rounded p-1.5 text-neutral-500 hover:bg-surface-hover hover:text-signal-go"
            >
              <Check className="h-4 w-4" />
            </button>
            <button
              type="button"
              aria-label={`Drop: ${label}`}
              title="Not needed any more"
              onClick={() => patch.mutate("dropped")}
              className="rounded p-1.5 text-neutral-500 hover:bg-surface-hover hover:text-signal-warn"
            >
              <X className="h-4 w-4" />
            </button>
          </>
        ) : (
          <button
            type="button"
            aria-label={`Back to wanted: ${label}`}
            onClick={() => patch.mutate("wanted")}
            className="rounded px-2 py-1 text-xs text-neutral-500 hover:bg-surface-hover hover:text-neutral-200"
          >
            Back to wanted
          </button>
        )}
        <button
          type="button"
          aria-label={`Delete: ${label}`}
          onClick={() => {
            if (window.confirm(`Remove "${label}" from the list?`)) remove.mutate();
          }}
          className="rounded px-2 py-1 text-xs text-neutral-600 hover:bg-surface-hover hover:text-signal-stop"
        >
          Delete
        </button>
      </div>
    </div>
  );
}
