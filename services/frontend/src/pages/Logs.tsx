// Logs — full-page live event stream + filters. Different from the
// bottom LogDrawer in that this is the dedicated page (more rows, filter
// chips, click-to-detail). Uses the same WebSocket.
import { useEffect, useRef, useState } from "react";

import type { WsFrame } from "@/api/types";
import { Activity, Terminal } from "@/shared/icons";
import { Pill } from "@/shared/Pill";

const MAX_EVENTS_KEPT = 500;

const WS_URL = (() => {
  if (typeof window === "undefined") return "";
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${window.location.host}/ws`;
})();

interface LogEntry {
  ts: number;
  frame: WsFrame;
}

const EVENT_TONE: Record<string, "info" | "accent" | "go" | "warn" | "stop" | "dim"> = {
  "track.discovered": "info",
  "track.normalized": "info",
  "search.completed": "info",
  "candidate.scored": "accent",
  "download.completed": "info",
  "validation.completed": "info",
  "metadata.enriched": "accent",
  "fingerprint.completed": "accent",
  "library.exported": "go",
  "review.requested": "warn",
  "retry.scheduled": "warn",
  "system.gear.changed": "dim",
};

function tone(eventType: string) {
  return EVENT_TONE[eventType] ?? "dim";
}

function useLogStream(): LogEntry[] {
  const [entries, setEntries] = useState<LogEntry[]>([]);
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;
    ws.onmessage = (event) => {
      try {
        const frame = JSON.parse(event.data) as WsFrame;
        setEntries((prev) => {
          const next = [...prev, { ts: Date.now(), frame }];
          if (next.length > MAX_EVENTS_KEPT) return next.slice(-MAX_EVENTS_KEPT);
          return next;
        });
      } catch {
        /* swallow */
      }
    };
    return () => {
      ws.close();
      wsRef.current = null;
    };
  }, []);

  return entries;
}

function formatTime(ts: number): string {
  const d = new Date(ts);
  return `${d.getHours().toString().padStart(2, "0")}:${d
    .getMinutes()
    .toString()
    .padStart(2, "0")}:${d.getSeconds().toString().padStart(2, "0")}`;
}

export function Logs() {
  const entries = useLogStream();
  const [filter, setFilter] = useState<string | null>(null);
  const scrollerRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom on new entries.
  useEffect(() => {
    const el = scrollerRef.current;
    if (!el) return;
    const isAtBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
    if (isAtBottom) el.scrollTop = el.scrollHeight;
  }, [entries.length]);

  const types = Array.from(new Set(entries.map((e) => e.frame.event_type)));
  const filtered = filter ? entries.filter((e) => e.frame.event_type === filter) : entries;

  return (
    <div className="flex h-full flex-col">
      <header className="flex shrink-0 items-center justify-between border-b border-surface-border bg-surface-panel px-6 py-3">
        <div className="flex items-center gap-2">
          <Terminal className="h-5 w-5 text-accent" />
          <h1 className="text-xl font-bold tracking-tight text-neutral-100">Logs</h1>
          <span className="ml-2 text-2xs uppercase tracking-wider text-neutral-500">
            {filtered.length} of {entries.length} events
          </span>
        </div>
        <div className="flex items-center gap-1.5 text-2xs text-neutral-500">
          <Activity className="h-3 w-3 animate-pulse text-signal-go" />
          <span>live · /ws</span>
        </div>
      </header>

      {types.length > 0 && (
        <div className="flex shrink-0 flex-wrap gap-1.5 border-b border-surface-border bg-surface-panel/60 px-6 py-2">
          <FilterChip label="all" active={filter == null} onClick={() => setFilter(null)} />
          {types.map((t) => (
            <FilterChip
              key={t}
              label={t}
              active={filter === t}
              tone={tone(t)}
              onClick={() => setFilter(t)}
            />
          ))}
        </div>
      )}

      <div
        ref={scrollerRef}
        className="min-h-0 flex-1 overflow-y-auto px-6 py-3 font-mono text-xs"
      >
        {filtered.length === 0 ? (
          <div className="py-12 text-center text-neutral-600">
            Waiting for pipeline events on /ws…
          </div>
        ) : (
          <table className="w-full">
            <tbody>
              {filtered.map((entry, i) => (
                <tr key={i} className="border-b border-surface-border/30 hover:bg-surface-hover/30">
                  <td className="w-20 py-1 text-neutral-700">{formatTime(entry.ts)}</td>
                  <td className="w-14 py-1">
                    <Pill tone={entry.frame.lane === "hot" ? "warn" : entry.frame.lane === "cold" ? "info" : "dim"}>
                      {entry.frame.lane ?? "—"}
                    </Pill>
                  </td>
                  <td className="w-56 py-1">
                    <Pill tone={tone(entry.frame.event_type)}>{entry.frame.event_type}</Pill>
                  </td>
                  <td className="py-1 text-neutral-500">
                    {JSON.stringify(entry.frame.data ?? {}).slice(0, 200)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

function FilterChip({
  label,
  active,
  onClick,
}: {
  label: string;
  active: boolean;
  onClick: () => void;
  tone?: "info" | "accent" | "go" | "warn" | "stop" | "dim";
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={
        "rounded-md border px-2 py-0.5 font-mono text-2xs uppercase tracking-wider transition " +
        (active
          ? "border-accent/50 bg-accent/15 text-accent"
          : "border-surface-border text-neutral-500 hover:border-neutral-700 hover:text-neutral-300")
      }
    >
      {label}
    </button>
  );
}
