// Sortable, info-dense track table — the workhorse of Library / Playlist /
// Logs-of-tracks displays. Rekordbox column layout: small cover, BPM/Key,
// artist, title, status, time-since-added. Rows are click-to-act.
import type { ReactNode } from "react";

import { CoverArt } from "@/shared/CoverArt";
import { StatusDot } from "@/shared/Pill";
import { statusLabel, statusTone } from "@/shared/statusTone";

export interface TrackRowShape {
  id: string;
  artist: string;
  title: string;
  status: string;
  duration_ms?: number;
  bpm?: number | null;
  camelot_key?: string | null;
  created_at?: string;
  bitrate?: number | null;
  codec?: string | null;
  size_bytes?: number | null;
}

interface Props {
  tracks: TrackRowShape[];
  onRowClick?: (track: TrackRowShape) => void;
  showStatus?: boolean;
  showAdded?: boolean;
  showQuality?: boolean;
  empty?: string;
  loading?: boolean;
  renderActions?: (track: TrackRowShape) => ReactNode;
}

function formatDuration(ms?: number): string {
  if (!ms || ms <= 0) return "—";
  const total = Math.floor(ms / 1000);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function formatRelative(iso?: string): string {
  if (!iso) return "—";
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return "—";
  const diff = Date.now() - t;
  const min = Math.round(diff / 60_000);
  if (min < 1) return "just now";
  if (min < 60) return `${min}m`;
  const hr = Math.round(min / 60);
  if (hr < 24) return `${hr}h`;
  const day = Math.round(hr / 24);
  return `${day}d`;
}

function formatQuality(t: TrackRowShape): string {
  if (!t.codec) return "—";
  if (t.codec === "flac") return "FLAC";
  if (t.codec === "mp3") return t.bitrate ? `${t.bitrate}` : "MP3";
  return t.codec.toUpperCase();
}

export function TrackTable({
  tracks,
  onRowClick,
  showStatus = true,
  showAdded = true,
  showQuality = false,
  empty = "No tracks",
  loading = false,
  renderActions,
}: Props) {
  if (loading) {
    return (
      <div className="panel rounded-md p-8 text-center text-sm text-neutral-500">
        Loading…
      </div>
    );
  }
  if (!tracks.length) {
    return (
      <div className="panel rounded-md p-8 text-center text-sm text-neutral-500">
        {empty}
      </div>
    );
  }

  return (
    <div className="panel overflow-hidden rounded-md">
      <table className="w-full">
        <thead>
          <tr className="border-b border-surface-border bg-surface-input text-label">
            <Th className="w-10" />
            <Th className="w-24">BPM · KEY</Th>
            <Th>ARTIST</Th>
            <Th>TITLE</Th>
            {showQuality && <Th className="w-20">FMT</Th>}
            <Th className="w-16">TIME</Th>
            {showStatus && <Th className="w-32">STATUS</Th>}
            {showAdded && <Th className="w-16 text-right">ADDED</Th>}
            {renderActions && <Th className="w-24 text-right">ACTION</Th>}
          </tr>
        </thead>
        <tbody>
          {tracks.map((t) => (
            <tr
              key={t.id}
              onClick={() => onRowClick?.(t)}
              className={
                "border-b border-surface-border/50 transition-colors last:border-0 " +
                (onRowClick ? "cursor-pointer hover-row" : "")
              }
            >
              <Td className="py-2">
                <CoverArt artist={t.artist} size="xs" trackId={t.id} />
              </Td>
              <Td>
                <span className="font-mono text-xs text-neutral-300">
                  {t.bpm ? Math.round(t.bpm) : "—"}
                </span>
                <span className="mx-1 text-neutral-700">·</span>
                <span className="font-mono text-xs text-neutral-400">
                  {t.camelot_key ?? "—"}
                </span>
              </Td>
              <Td>
                <span className="text-sm text-neutral-200">{t.artist}</span>
              </Td>
              <Td>
                <span className="text-sm text-neutral-100">{t.title}</span>
              </Td>
              {showQuality && (
                <Td>
                  <span className="font-mono text-2xs uppercase text-neutral-400">
                    {formatQuality(t)}
                  </span>
                </Td>
              )}
              <Td>
                <span className="font-mono text-xs text-neutral-400">
                  {formatDuration(t.duration_ms)}
                </span>
              </Td>
              {showStatus && (
                <Td>
                  <div className="flex items-center gap-1.5">
                    <StatusDot tone={statusTone(t.status)} />
                    <span className="text-xs text-neutral-300">{statusLabel(t.status)}</span>
                  </div>
                </Td>
              )}
              {showAdded && (
                <Td className="text-right">
                  <span className="font-mono text-2xs text-neutral-500">
                    {formatRelative(t.created_at)}
                  </span>
                </Td>
              )}
              {renderActions && (
                <Td className="text-right">{renderActions(t)}</Td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Th({ className = "", children }: { className?: string; children?: ReactNode }) {
  return (
    <th className={"px-3 py-2 text-left " + className}>{children}</th>
  );
}

function Td({ className = "", children }: { className?: string; children?: ReactNode }) {
  return (
    <td className={"px-3 py-2.5 align-middle " + className}>{children}</td>
  );
}
