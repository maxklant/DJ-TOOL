// Bottom log drawer — collapsible. When open, shows a live stream of
// WebSocket events from /ws. Color-coded by event type.
import { useEffect, useRef, useState } from "react";

import type { WsFrame } from "@/api/types";
import { Terminal, X } from "@/shared/icons";
import { useUiStore } from "@/store/ui";

const MAX_EVENTS_KEPT = 200;

const EVENT_TONE_CLASS: Record<string, string> = {
  "track.discovered": "text-signal-info",
  "track.normalized": "text-signal-info",
  "search.completed": "text-signal-info",
  "candidate.scored": "text-accent",
  "download.completed": "text-signal-info",
  "validation.completed": "text-signal-info",
  "metadata.enriched": "text-accent",
  "fingerprint.completed": "text-accent",
  "library.exported": "text-signal-go",
  "review.requested": "text-signal-warn",
  "retry.scheduled": "text-signal-warn",
  "system.gear.changed": "text-signal-dim",
};

function tone(eventType: string): string {
  return EVENT_TONE_CLASS[eventType] ?? "text-neutral-400";
}

interface LogEntry {
  ts: number;
  frame: WsFrame;
}

const WS_URL = (() => {
  if (typeof window === "undefined") return "";
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${window.location.host}/ws`;
})();

function useLogStream(enabled: boolean): LogEntry[] {
  const [entries, setEntries] = useState<LogEntry[]>([]);
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    if (!enabled) return;
    if (wsRef.current) return;
    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;
    ws.onmessage = (event) => {
      try {
        const frame = JSON.parse(event.data) as WsFrame;
        setEntries((prev) => {
          const next = [...prev, { ts: Date.now(), frame }];
          if (next.length > MAX_EVENTS_KEPT) {
            return next.slice(-MAX_EVENTS_KEPT);
          }
          return next;
        });
      } catch {
        /* swallow */
      }
    };
    ws.onclose = () => {
      if (wsRef.current === ws) wsRef.current = null;
    };
    return () => {
      ws.close();
      if (wsRef.current === ws) wsRef.current = null;
    };
  }, [enabled]);

  return entries;
}

function formatTime(ts: number): string {
  const d = new Date(ts);
  return `${d.getHours().toString().padStart(2, "0")}:${d
    .getMinutes()
    .toString()
    .padStart(2, "0")}:${d.getSeconds().toString().padStart(2, "0")}`;
}

export function LogDrawer() {
  const open = useUiStore((s) => s.logDrawerOpen);
  const toggle = useUiStore((s) => s.toggleLogDrawer);
  const entries = useLogStream(open);
  const scrollerRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom on new entries (unless user scrolled up).
  useEffect(() => {
    const el = scrollerRef.current;
    if (!el) return;
    const isAtBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 50;
    if (isAtBottom) el.scrollTop = el.scrollHeight;
  }, [entries.length]);

  if (!open) {
    return (
      <button
        type="button"
        onClick={toggle}
        aria-label="Open log drawer"
        className="fixed bottom-0 left-1/2 z-30 -translate-x-1/2 rounded-t border border-b-0 border-surface-border bg-surface-panel px-3 py-1 text-2xs font-mono text-neutral-500 transition hover:text-accent"
      >
        <Terminal className="mr-1 inline h-3 w-3" />
        Logs
      </button>
    );
  }

  return (
    <aside className="flex h-64 shrink-0 flex-col border-t border-surface-border bg-surface-panel">
      <div className="flex h-8 shrink-0 items-center justify-between border-b border-surface-border px-3">
        <div className="flex items-center gap-2 text-label">
          <Terminal className="h-3 w-3" />
          <span>Live log stream</span>
          <span className="font-mono text-2xs text-neutral-600">
            ({entries.length})
          </span>
        </div>
        <button
          type="button"
          onClick={toggle}
          aria-label="Close log drawer"
          className="rounded p-1 text-neutral-500 hover:bg-surface-hover hover:text-neutral-200"
        >
          <X className="h-3 w-3" />
        </button>
      </div>
      <div
        ref={scrollerRef}
        className="min-h-0 flex-1 overflow-y-auto px-3 py-1.5 font-mono text-2xs"
      >
        {entries.length === 0 ? (
          <div className="py-4 text-center text-neutral-600">
            Waiting for pipeline events…
          </div>
        ) : (
          entries.map((entry, i) => (
            <div key={i} className="flex gap-2 py-0.5">
              <span className="text-neutral-700">{formatTime(entry.ts)}</span>
              <span className="w-12 text-neutral-600">{entry.frame.lane ?? "-"}</span>
              <span className={tone(entry.frame.event_type) + " w-44 truncate"}>
                {entry.frame.event_type}
              </span>
              <span className="flex-1 truncate text-neutral-500">
                {(() => {
                  const tid = entry.frame.data?.track_id as string | undefined;
                  if (!tid) return "";
                  return tid.slice(0, 8);
                })()}
              </span>
            </div>
          ))
        )}
      </div>
    </aside>
  );
}
