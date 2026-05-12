import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { BUCKETS, type WsFrame } from "@/api/types";
import { gearQueryKey, trackQueryKey } from "@/api/client";

// Connect once at app startup. On every frame, invalidate the TanStack Query
// keys that the event could have changed; TanStack re-fetches in the
// background and the UI updates within ~1s end-to-end (api roundtrip-bound).
//
// We could be more precise (only invalidate the affected bucket) by parsing
// status from the payload, but the cost of invalidating all 5 buckets is one
// REST call per panel — cheap at single-user scale.

const WS_URL = (() => {
  if (typeof window === "undefined") return "";
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${window.location.host}/ws`;
})();

const RECONNECT_DELAY_MS = 2_000;

export function useDashboardWebSocket(): void {
  const queryClient = useQueryClient();
  const wsRef = useRef<WebSocket | null>(null);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    let cancelled = false;

    function connect() {
      if (cancelled) return;
      const ws = new WebSocket(WS_URL);
      wsRef.current = ws;

      ws.onmessage = (event) => {
        try {
          const frame = JSON.parse(event.data) as WsFrame;
          handleFrame(frame, queryClient);
        } catch {
          // Ignore parse errors — backend never emits non-JSON.
        }
      };

      ws.onclose = () => {
        wsRef.current = null;
        if (cancelled) return;
        timerRef.current = window.setTimeout(connect, RECONNECT_DELAY_MS);
      };

      ws.onerror = () => {
        // onclose will follow; reconnect happens there.
      };
    }

    connect();

    return () => {
      cancelled = true;
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, [queryClient]);
}

function handleFrame(frame: WsFrame, qc: ReturnType<typeof useQueryClient>): void {
  // Status-mutation events: invalidate every bucket. We could narrow per
  // event_type, but the bucket mapping is on the backend and the frontend
  // shouldn't duplicate it.
  const mutates = STATUS_MUTATING_EVENTS.has(frame.event_type);
  if (mutates) {
    for (const bucket of BUCKETS) {
      qc.invalidateQueries({ queryKey: trackQueryKey(bucket) });
    }
  }
  // Gear is its own key; some workers may write it (V1 only the dashboard
  // does, but be safe).
  if (frame.event_type === "system.gear.changed") {
    qc.invalidateQueries({ queryKey: gearQueryKey });
  }
}

const STATUS_MUTATING_EVENTS = new Set<string>([
  "track.discovered",
  "track.normalized",
  "search.completed",
  "candidate.scored",
  "download.completed",
  "validation.completed",
  "metadata.enriched",
  "fingerprint.completed",
  "library.exported",
  "review.requested",
  "retry.scheduled",
]);
