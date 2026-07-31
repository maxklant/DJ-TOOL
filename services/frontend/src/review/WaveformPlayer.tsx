import { useEffect, useRef, useState } from "react";
import WaveSurfer from "wavesurfer.js";

import { api } from "@/api/client";

interface Props {
  trackId: string;
  autoplay?: boolean;
}

interface PeaksFile {
  peaks: number[];
  sample_rate: number;
}

export function WaveformPlayer({ trackId, autoplay = true }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const wsRef = useRef<WaveSurfer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    let cancelled = false;
    if (!containerRef.current) return;

    const ws = WaveSurfer.create({
      container: containerRef.current,
      height: 72,
      waveColor: "#a78bfa",
      progressColor: "#6d28d9",
      cursorColor: "#f5f5f5",
      barWidth: 2,
      barGap: 1,
      normalize: true,
      interact: true,
    });
    wsRef.current = ws;
    ws.on("play", () => setPlaying(true));
    ws.on("pause", () => setPlaying(false));
    ws.on("finish", () => setPlaying(false));

    (async () => {
      try {
        const resp = await fetch(api.waveformUrl(trackId));
        if (!resp.ok) {
          if (!cancelled) setError(`waveform ${resp.status}`);
          return;
        }
        const data = (await resp.json()) as PeaksFile;
        if (cancelled) return;
        // wavesurfer.js expects peaks as `peaks[channel][sample]`; our
        // metadata-worker writes mono so wrap in a single-channel outer.
        await ws.load(
          api.audioUrl(trackId),
          [data.peaks],
          data.peaks.length / data.sample_rate,
        );
        if (cancelled) return;
        if (autoplay) {
          try {
            await ws.play();
          } catch {
            // Browsers block autoplay without user interaction; silently fall
            // back to the user pressing space.
          }
        }
      } catch (err) {
        if (!cancelled) setError((err as Error).message);
      }
    })();

    return () => {
      cancelled = true;
      try {
        ws.destroy();
      } catch {
        // ignore double-destroy
      }
      if (wsRef.current === ws) wsRef.current = null;
    };
  }, [trackId, autoplay]);

  // Space-bar play/pause — skip when focus is inside a text input so the user
  // can still type without accidentally toggling playback.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.code !== "Space") return;
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      e.preventDefault();
      wsRef.current?.playPause();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div data-testid="waveform-player">
      <div ref={containerRef} aria-label="Waveform" />
      {error && <p className="mt-1 text-xs text-rose-500">{error}</p>}
      {!error && (
        <p className="mt-1 text-right font-mono text-2xs text-neutral-600">
          {playing ? "▶ playing" : "⏸ paused"} · space to toggle
        </p>
      )}
    </div>
  );
}
