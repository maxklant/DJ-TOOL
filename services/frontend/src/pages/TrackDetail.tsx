// Per-track inspector — full detail view. Shows the track header (cover,
// bpm/key, status, retry button), all candidates ranked by score, all
// downloads with disk-existence check, live phase, retry log, and an
// inline audio player when a download exists.
import { useQuery } from "@tanstack/react-query";

import {
  api,
  trackDetailQueryKey,
} from "@/api/client";
import type {
  CandidateDetail,
  DownloadDetail,
  RetryLogDetail,
} from "@/api/types";
import { CoverArt } from "@/shared/CoverArt";
import { ChevronLeft, Disc, Inbox } from "@/shared/icons";
import { KeyBpmBadge } from "@/shared/KeyBpmBadge";
import { Pill, StatusDot } from "@/shared/Pill";
import { RetryButton } from "@/shared/RetryButton";
import { statusLabel, statusTone } from "@/shared/statusTone";
import { useUiStore } from "@/store/ui";

const RETRYABLE_STATUSES = new Set(["rejected", "failed_review", "downloading"]);

export function TrackDetail() {
  const trackId = useUiStore((s) => s.selectedTrackId);
  const setView = useUiStore((s) => s.setView);

  if (!trackId) {
    return (
      <EmptyState
        message="No track selected."
        onBack={() => setView("library")}
      />
    );
  }
  return <Body trackId={trackId} />;
}

function Body({ trackId }: { trackId: string }) {
  const setView = useUiStore((s) => s.setView);
  const openPlaylist = useUiStore((s) => s.openPlaylist);

  const query = useQuery({
    queryKey: trackDetailQueryKey(trackId),
    queryFn: () => api.getTrackDetail(trackId),
  });

  if (query.isLoading) {
    return <EmptyState message="Loading track…" onBack={() => setView("library")} />;
  }
  if (query.error || !query.data) {
    return (
      <EmptyState
        message="Failed to load track."
        tone="stop"
        onBack={() => setView("library")}
      />
    );
  }

  const t = query.data;
  const playableDownload = t.downloads.find((d) => d.file_exists);
  const showRetry = RETRYABLE_STATUSES.has(t.status);

  return (
    <div className="grid-bg min-h-full">
      <div className="mx-auto max-w-5xl space-y-5 p-6">
        <button
          type="button"
          onClick={() => setView("library")}
          className="inline-flex items-center gap-1.5 rounded-full bg-surface-card px-3 py-1.5 text-2xs font-mono uppercase tracking-wider text-neutral-400 transition hover:bg-surface-hover hover:text-accent"
        >
          <ChevronLeft className="h-3 w-3" />
          Back
        </button>

        <section className="card overflow-hidden rounded-md">
          <div className="border-b border-surface-border bg-surface-input px-5 py-3">
            <div className="flex items-center gap-2 text-label">
              <StatusDot tone={statusTone(t.status)} />
              <span>{statusLabel(t.status)} · {t.bucket}</span>
              {t.playlist_id && t.playlist_name && (
                <button
                  type="button"
                  onClick={() => openPlaylist(t.playlist_id!)}
                  className="ml-auto inline-flex items-center gap-1 rounded-full bg-surface-card px-2 py-0.5 text-2xs hover:text-accent"
                >
                  <Inbox className="h-3 w-3" />
                  {t.playlist_name}
                </button>
              )}
            </div>
          </div>
          <div className="flex flex-col gap-5 p-5 sm:flex-row sm:items-end">
            <CoverArt artist={t.artist} size="lg" trackId={t.id} />
            <div className="min-w-0 flex-1">
              <p className="truncate text-2xs font-mono uppercase tracking-[0.18em] text-neutral-500">
                {t.artist}
              </p>
              <h1 className="mt-1 truncate text-3xl font-bold tracking-tight text-neutral-100">
                {t.title}
              </h1>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <KeyBpmBadge bpm={t.bpm} camelotKey={t.camelot_key} />
                <span className="font-mono text-2xs text-neutral-500">
                  {formatDuration(t.duration_ms)}
                </span>
                {t.isrc && (
                  <Pill tone="dim" mono>
                    isrc {t.isrc}
                  </Pill>
                )}
              </div>
              {showRetry && (
                <div className="mt-4">
                  <RetryButton trackId={t.id} size="md" />
                </div>
              )}
            </div>
          </div>
        </section>

        {playableDownload && (
          <section className="card rounded-md p-4">
            <h2 className="text-label mb-2 flex items-center gap-2">
              <Disc className="h-3 w-3 text-accent" />
              Audio preview
            </h2>
            <audio
              controls
              preload="none"
              src={api.audioUrl(t.id)}
              className="w-full"
            >
              Audio playback not supported.
            </audio>
            <p className="mt-2 font-mono text-2xs text-neutral-600">
              {playableDownload.file_path}
            </p>
          </section>
        )}

        <section>
          <CandidateSection candidates={t.candidates} />
        </section>

        <section>
          <h2 className="text-label mb-2">
            Downloads · {t.downloads.length}
          </h2>
          {t.downloads.length === 0 ? (
            <div className="panel rounded-md p-6 text-center text-sm text-neutral-500">
              No download initiated yet.
            </div>
          ) : (
            <div className="panel divide-y divide-surface-border/50 rounded-md">
              {t.downloads.map((d) => (
                <DownloadRow key={d.id} download={d} />
              ))}
            </div>
          )}
        </section>

        {(t.phase.phase || t.retry_log.length > 0) && (
          <section className="grid gap-4 md:grid-cols-2">
            <PhaseCard
              phase={t.phase.phase}
              updatedAt={t.phase.updated_at}
              worker={t.phase.worker}
            />
            <RetryLogCard retries={t.retry_log} />
          </section>
        )}

        <footer className="card rounded-md p-3">
          <p className="text-2xs font-mono text-neutral-600">
            track id: {t.id}
          </p>
          <p className="text-2xs font-mono text-neutral-600">
            spotify uri: {t.spotify_uri}
          </p>
        </footer>
      </div>
    </div>
  );
}

function isBitrateRejected(c: CandidateDetail): boolean {
  return (
    c.score === 0 &&
    c.codec === "mp3" &&
    c.bitrate !== null &&
    c.bitrate <= 256
  );
}

function CandidateSection({ candidates }: { candidates: CandidateDetail[] }) {
  const bitrateRejectedCount = candidates.filter(isBitrateRejected).length;
  const scoreable = candidates.filter((c) => !isBitrateRejected(c));

  return (
    <>
      <h2 className="text-label mb-2">
        Candidates · {candidates.length}
      </h2>
      {candidates.length === 0 ? (
        <div className="panel rounded-md p-6 text-center text-sm text-neutral-500">
          No candidates — Soulseek search returned nothing for this track.
        </div>
      ) : (
        <>
          {bitrateRejectedCount > 0 && scoreable.length === 0 && (
            <div className="mb-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-300">
              {bitrateRejectedCount} candidate{bitrateRejectedCount > 1 ? "s" : ""} found on Soulseek but all rejected — MP3 bitrate below the 320 kbps floor.
            </div>
          )}
          {bitrateRejectedCount > 0 && scoreable.length > 0 && (
            <div className="mb-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-300">
              {bitrateRejectedCount} candidate{bitrateRejectedCount > 1 ? "s" : ""} pre-rejected for bitrate (below 320 kbps MP3 floor).
            </div>
          )}
          <div className="panel divide-y divide-surface-border/50 rounded-md">
            {candidates.map((c, i) => (
              <CandidateRow key={c.id} candidate={c} rank={i + 1} />
            ))}
          </div>
        </>
      )}
    </>
  );
}

function CandidateRow({
  candidate,
  rank,
}: {
  candidate: CandidateDetail;
  rank: number;
}) {
  const rejected = isBitrateRejected(candidate);
  return (
    <div className={`flex items-start gap-3 p-3 ${rejected ? "opacity-50" : ""}`}>
      <span className="w-6 shrink-0 text-right font-mono text-xs text-neutral-500">
        #{rank}
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate font-mono text-xs text-neutral-200">
          {candidate.filename}
        </p>
        <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-2xs text-neutral-500">
          <span className="font-semibold text-neutral-300">
            {candidate.uploader}
          </span>
          {candidate.codec && (
            <span className="font-mono uppercase">{candidate.codec}</span>
          )}
          {candidate.bitrate && (
            <span className="font-mono">{candidate.bitrate} kbps</span>
          )}
          {candidate.size && (
            <span className="font-mono">{formatFileSize(candidate.size)}</span>
          )}
          {!rejected && (
            <span className="font-mono">
              conf {Math.round(candidate.confidence * 100)}%
            </span>
          )}
          {rejected && (
            <span className="font-mono text-amber-500">rejected: bitrate</span>
          )}
        </p>
      </div>
      <Pill tone={rejected ? "dim" : "accent"} mono>
        {rejected ? "—" : candidate.score}
      </Pill>
    </div>
  );
}

function DownloadRow({ download }: { download: DownloadDetail }) {
  const tone = download.file_exists ? "go" : "stop";
  return (
    <div className="p-3">
      <div className="flex items-center gap-2">
        <StatusDot tone={tone} />
        <span className="font-mono text-2xs uppercase text-neutral-400">
          {download.status ?? "—"}
        </span>
        <span className="ml-auto font-mono text-2xs text-neutral-500">
          {download.file_exists
            ? formatFileSize(download.file_size_on_disk ?? download.filesize ?? 0)
            : "file missing"}
        </span>
      </div>
      <p className="mt-1 truncate font-mono text-2xs text-neutral-300">
        {download.file_path}
      </p>
      {download.hash_sha256 && (
        <p className="mt-0.5 truncate font-mono text-2xs text-neutral-600">
          sha256 {download.hash_sha256.slice(0, 24)}…
        </p>
      )}
    </div>
  );
}

function PhaseCard({
  phase,
  updatedAt,
  worker,
}: {
  phase: string | null;
  updatedAt: string | null;
  worker: string | null;
}) {
  return (
    <div className="card rounded-md p-4">
      <h3 className="text-label mb-2">Live phase</h3>
      {phase ? (
        <>
          <p className="font-mono text-sm text-neutral-200">{phase}</p>
          <p className="mt-1 text-2xs text-neutral-500">
            {worker ?? "?"} · {formatRelative(updatedAt)}
          </p>
        </>
      ) : (
        <p className="text-2xs text-neutral-600">
          No worker has reported recently (TTL expired or never touched).
        </p>
      )}
    </div>
  );
}

function RetryLogCard({ retries }: { retries: RetryLogDetail[] }) {
  return (
    <div className="card rounded-md p-4">
      <h3 className="text-label mb-2">
        Retry log · {retries.length}
      </h3>
      {retries.length === 0 ? (
        <p className="text-2xs text-neutral-600">No retries recorded.</p>
      ) : (
        <ul className="space-y-2">
          {retries.slice(0, 6).map((r) => (
            <li key={r.id} className="text-2xs">
              <div className="flex items-center justify-between font-mono text-neutral-400">
                <span>
                  {r.stage} · attempt {r.attempt}
                </span>
                <span className="text-neutral-600">
                  {formatRelative(r.failed_at)}
                </span>
              </div>
              <p className="mt-0.5 truncate text-signal-stop">{r.reason}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function EmptyState({
  message,
  tone = "dim",
  onBack,
}: {
  message: string;
  tone?: "dim" | "stop";
  onBack: () => void;
}) {
  return (
    <div className="grid-bg min-h-full">
      <div className="mx-auto max-w-3xl space-y-4 p-6">
        <button
          type="button"
          onClick={onBack}
          className="inline-flex items-center gap-1.5 rounded-full bg-surface-card px-3 py-1.5 text-2xs font-mono uppercase tracking-wider text-neutral-400 transition hover:bg-surface-hover hover:text-accent"
        >
          <ChevronLeft className="h-3 w-3" />
          Back
        </button>
        <div className="card rounded-md p-8 text-center">
          <p className={tone === "stop" ? "text-signal-stop" : "text-neutral-500"}>
            {message}
          </p>
        </div>
      </div>
    </div>
  );
}

function formatDuration(ms: number): string {
  const total = Math.floor(ms / 1000);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function formatFileSize(bytes: number): string {
  if (!bytes) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(0)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

function formatRelative(iso: string | null): string {
  if (!iso) return "—";
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return "—";
  const diff = Date.now() - t;
  const min = Math.round(diff / 60_000);
  if (min < 1) return "just now";
  if (min < 60) return `${min}m ago`;
  const hr = Math.round(min / 60);
  if (hr < 24) return `${hr}h ago`;
  const day = Math.round(hr / 24);
  return `${day}d ago`;
}
