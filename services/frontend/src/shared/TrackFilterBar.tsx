// Reusable filter row — BPM range, Camelot key dropdown, duration range,
// sort. State is controlled by the parent so multiple places (Library +
// Playlist deep-dive) can stash their own filter scope without colliding.
import type { TrackSortBy, TrackSortDir } from "@/api/client";
import { X } from "@/shared/icons";

export const SORT_OPTIONS: { value: TrackSortBy; label: string }[] = [
  { value: "added", label: "Recently added" },
  { value: "bpm", label: "BPM" },
  { value: "key", label: "Key" },
  { value: "duration", label: "Length" },
  { value: "artist", label: "Artist" },
  { value: "title", label: "Title" },
];

// All Camelot wheel slots, sorted in DJ-friendly order (numeric then letter).
const CAMELOT_KEYS: string[] = [
  "1A", "1B", "2A", "2B", "3A", "3B", "4A", "4B", "5A", "5B",
  "6A", "6B", "7A", "7B", "8A", "8B", "9A", "9B", "10A", "10B",
  "11A", "11B", "12A", "12B",
];

export interface TrackFilters {
  bpmMin: number | null;
  bpmMax: number | null;
  camelotKey: string | null;
  durationMinSec: number | null;
  durationMaxSec: number | null;
  sortBy: TrackSortBy | null;
  sortDir: TrackSortDir;
}

export const EMPTY_FILTERS: TrackFilters = {
  bpmMin: null,
  bpmMax: null,
  camelotKey: null,
  durationMinSec: null,
  durationMaxSec: null,
  sortBy: null,
  sortDir: "desc",
};

export function filtersAreEmpty(f: TrackFilters): boolean {
  return (
    f.bpmMin == null &&
    f.bpmMax == null &&
    !f.camelotKey &&
    f.durationMinSec == null &&
    f.durationMaxSec == null &&
    f.sortBy == null
  );
}

interface Props {
  value: TrackFilters;
  onChange: (next: TrackFilters) => void;
}

export function TrackFilterBar({ value, onChange }: Props) {
  const set = <K extends keyof TrackFilters>(k: K, v: TrackFilters[K]) =>
    onChange({ ...value, [k]: v });
  const clear = () => onChange(EMPTY_FILTERS);
  return (
    <div className="card flex flex-wrap items-end gap-3 rounded-md p-3">
      <Group label="BPM">
        <NumberInput
          value={value.bpmMin}
          onChange={(v) => set("bpmMin", v)}
          placeholder="min"
          min={40}
          max={250}
        />
        <span className="text-neutral-600">–</span>
        <NumberInput
          value={value.bpmMax}
          onChange={(v) => set("bpmMax", v)}
          placeholder="max"
          min={40}
          max={250}
        />
      </Group>
      <Group label="Key">
        <select
          value={value.camelotKey ?? ""}
          onChange={(e) => set("camelotKey", e.target.value || null)}
          className="rounded border border-surface-border bg-surface-input px-2 py-1 text-xs font-mono text-neutral-200 focus:border-accent focus:outline-none"
        >
          <option value="">Any</option>
          {CAMELOT_KEYS.map((k) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </select>
      </Group>
      <Group label="Length (s)">
        <NumberInput
          value={value.durationMinSec}
          onChange={(v) => set("durationMinSec", v)}
          placeholder="min"
          min={0}
          max={3600}
        />
        <span className="text-neutral-600">–</span>
        <NumberInput
          value={value.durationMaxSec}
          onChange={(v) => set("durationMaxSec", v)}
          placeholder="max"
          min={0}
          max={3600}
        />
      </Group>
      <Group label="Sort">
        <select
          value={value.sortBy ?? ""}
          onChange={(e) =>
            set(
              "sortBy",
              (e.target.value || null) as TrackSortBy | null,
            )
          }
          className="rounded border border-surface-border bg-surface-input px-2 py-1 text-xs text-neutral-200 focus:border-accent focus:outline-none"
        >
          <option value="">Default</option>
          {SORT_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={() =>
            set("sortDir", value.sortDir === "asc" ? "desc" : "asc")
          }
          disabled={!value.sortBy}
          title="Toggle sort direction"
          className="rounded border border-surface-border bg-surface-input px-2 py-1 font-mono text-xs text-neutral-200 hover:border-accent hover:text-accent disabled:cursor-not-allowed disabled:opacity-50"
        >
          {value.sortDir === "asc" ? "↑" : "↓"}
        </button>
      </Group>
      {!filtersAreEmpty(value) && (
        <button
          type="button"
          onClick={clear}
          className="ml-auto inline-flex items-center gap-1 rounded border border-surface-border px-2 py-1 text-2xs font-mono uppercase tracking-wider text-neutral-400 hover:bg-surface-hover hover:text-neutral-100"
        >
          <X className="h-3 w-3" />
          Clear filters
        </button>
      )}
    </div>
  );
}

function Group({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <label className="flex items-center gap-2">
      <span className="text-2xs uppercase tracking-wider text-neutral-500">
        {label}
      </span>
      <span className="flex items-center gap-1">{children}</span>
    </label>
  );
}

function NumberInput({
  value,
  onChange,
  placeholder,
  min,
  max,
}: {
  value: number | null;
  onChange: (v: number | null) => void;
  placeholder?: string;
  min?: number;
  max?: number;
}) {
  return (
    <input
      type="number"
      inputMode="numeric"
      value={value ?? ""}
      onChange={(e) => {
        const raw = e.target.value.trim();
        if (raw === "") return onChange(null);
        const n = Number(raw);
        if (Number.isNaN(n)) return;
        onChange(n);
      }}
      placeholder={placeholder}
      min={min}
      max={max}
      className="w-16 rounded border border-surface-border bg-surface-input px-1.5 py-1 text-xs text-neutral-200 placeholder-neutral-600 focus:border-accent focus:outline-none"
    />
  );
}

export function filtersToApiExtras(f: TrackFilters) {
  return {
    bpmMin: f.bpmMin,
    bpmMax: f.bpmMax,
    camelotKey: f.camelotKey,
    durationMinMs: f.durationMinSec == null ? null : f.durationMinSec * 1000,
    durationMaxMs: f.durationMaxSec == null ? null : f.durationMaxSec * 1000,
    sortBy: f.sortBy,
    sortDir: f.sortBy ? f.sortDir : null,
  };
}
