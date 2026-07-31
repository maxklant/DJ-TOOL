// Stats — pipeline health snapshot. Worker heartbeats, status histogram,
// per-hour throughput sparkline, disk-vs-DB audit toggle.
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import {
  api,
  auditDiskQueryKey,
  gearQueryKey,
  statsQueryKey,
} from "@/api/client";
import type {
  DiskAuditResult,
  ThroughputBucket,
  WorkerHealth,
} from "@/api/types";
import { Activity, AlertTriangle, Disc, Refresh } from "@/shared/icons";
import { Pill, StatusDot } from "@/shared/Pill";

const STATS_POLL_INTERVAL_MS = 5_000;

export function Stats() {
  const { data, isPending } = useQuery({
    queryKey: statsQueryKey,
    queryFn: () => api.getStats(),
    refetchInterval: STATS_POLL_INTERVAL_MS,
  });

  return (
    <div className="grid-bg min-h-full">
      <div className="mx-auto max-w-screen-xl space-y-5 p-6">
        <header className="flex items-center gap-2">
          <Activity className="h-5 w-5 text-accent" />
          <h1 className="text-xl font-bold tracking-tight text-neutral-100">
            Pipeline stats
          </h1>
          <span className="ml-auto text-2xs uppercase tracking-wider text-neutral-500">
            Refreshes every {STATS_POLL_INTERVAL_MS / 1000}s
          </span>
        </header>

        <section>
          <h2 className="text-label mb-2">Worker heartbeats</h2>
          {isPending || !data ? (
            <div className="card h-32 animate-pulse rounded-md" />
          ) : (
            <div className="grid grid-cols-2 gap-2 md:grid-cols-3 lg:grid-cols-5">
              {data.workers.map((w) => (
                <WorkerCard key={w.name} worker={w} />
              ))}
            </div>
          )}
        </section>

        <GearSlotsSection
          hotActive={data?.hot_active ?? 0}
          coldActive={data?.cold_active ?? 0}
          isPending={isPending || !data}
        />

        <section className="grid gap-5 lg:grid-cols-2">
          <ThroughputCard buckets={data?.exports_per_hour ?? []} last24h={data?.exports_last_24h ?? 0} />
          <StatusHistogramCard
            counts={(data?.status_counts ?? []).slice().sort(
              (a, b) => b.count - a.count
            )}
          />
        </section>

        <AuditDiskSection />
      </div>
    </div>
  );
}

function GearSlotsSection({
  hotActive,
  coldActive,
  isPending,
}: {
  hotActive: number;
  coldActive: number;
  isPending: boolean;
}) {
  const { data: gear } = useQuery({
    queryKey: gearQueryKey,
    queryFn: () => api.getGear(),
    refetchInterval: STATS_POLL_INTERVAL_MS,
  });

  const caps = gear ? gear.caps[gear.gear] : null;

  return (
    <section>
      <h2 className="text-label mb-2">Gear slots active</h2>
      {isPending || !gear || !caps ? (
        <div className="card h-16 animate-pulse rounded-md" />
      ) : (
        <div className="card flex items-center gap-6 rounded-md p-4">
          <span className="rounded bg-surface-border px-2 py-0.5 font-mono text-xs uppercase tracking-wider text-neutral-300">
            {gear.gear}
          </span>
          <LaneSlots lane="hot" active={hotActive} cap={caps.hot} />
          <LaneSlots lane="cold" active={coldActive} cap={caps.cold} />
        </div>
      )}
    </section>
  );
}

function LaneSlots({
  lane,
  active,
  cap,
}: {
  lane: "hot" | "cold";
  active: number;
  cap: number;
}) {
  const atCap = cap > 0 && active >= cap;
  return (
    <div className="flex items-center gap-2">
      <span className="font-mono text-2xs uppercase tracking-wider text-neutral-500">
        {lane}
      </span>
      <div className="flex gap-1">
        {cap === 0 ? (
          <span className="font-mono text-2xs text-neutral-600">paused</span>
        ) : (
          Array.from({ length: cap }, (_, i) => (
            <div
              key={i}
              className={
                "h-3 w-3 rounded-sm " +
                (i < active
                  ? atCap
                    ? "bg-signal-warn"
                    : "bg-accent"
                  : "bg-surface-border")
              }
            />
          ))
        )}
      </div>
      {cap > 0 && (
        <span
          className={
            "font-mono text-xs " +
            (atCap ? "text-signal-warn" : "text-neutral-400")
          }
        >
          {active}/{cap}
        </span>
      )}
    </div>
  );
}

function WorkerCard({ worker }: { worker: WorkerHealth }) {
  const isAlive = worker.alive;
  return (
    <div
      className={
        "card flex flex-col gap-1 rounded-md p-3 " +
        (isAlive ? "" : "border-signal-stop/40")
      }
    >
      <div className="flex items-center gap-1.5">
        <StatusDot tone={isAlive ? "go" : "stop"} pulse={isAlive} />
        <span className="truncate text-xs font-mono text-neutral-200">
          {worker.name}
        </span>
      </div>
      <span className="font-mono text-2xs text-neutral-500">
        {isAlive
          ? `seen ${worker.last_seen_seconds_ago ?? "?"}s ago`
          : "no heartbeat"}
      </span>
    </div>
  );
}

function ThroughputCard({
  buckets,
  last24h,
}: {
  buckets: ThroughputBucket[];
  last24h: number;
}) {
  const max = Math.max(1, ...buckets.map((b) => b.exported));
  // Display newest on the right.
  const ordered = [...buckets].reverse();
  return (
    <div className="card rounded-md p-4">
      <div className="flex items-baseline justify-between">
        <h2 className="text-label">Exports · last 24h</h2>
        <span className="font-mono text-3xl font-bold text-neutral-100">
          {last24h}
        </span>
      </div>
      <div className="mt-4 flex h-24 items-end gap-px">
        {ordered.map((b) => {
          const h = Math.max(2, (b.exported / max) * 96);
          return (
            <div
              key={b.hour_ago}
              title={`${b.hour_ago}h ago · ${b.exported} exports`}
              className={
                "flex-1 rounded-t transition " +
                (b.exported > 0 ? "bg-accent" : "bg-surface-border")
              }
              style={{ height: `${h}px` }}
            />
          );
        })}
      </div>
      <p className="mt-2 text-2xs text-neutral-600">
        Oldest hour on the left, current hour on the right.
      </p>
    </div>
  );
}

function StatusHistogramCard({
  counts,
}: {
  counts: { status: string; count: number }[];
}) {
  if (counts.length === 0) {
    return (
      <div className="card rounded-md p-4">
        <h2 className="text-label mb-2">Track statuses</h2>
        <p className="text-2xs text-neutral-600">No tracks in DB.</p>
      </div>
    );
  }
  const total = counts.reduce((acc, c) => acc + c.count, 0);
  return (
    <div className="card rounded-md p-4">
      <div className="flex items-baseline justify-between">
        <h2 className="text-label">Track statuses</h2>
        <span className="font-mono text-3xl font-bold text-neutral-100">
          {total}
        </span>
      </div>
      <ul className="mt-3 space-y-2">
        {counts.map((c) => (
          <li key={c.status} className="flex items-center gap-2">
            <span className="w-44 truncate font-mono text-2xs uppercase tracking-wider text-neutral-400">
              {c.status}
            </span>
            <div className="relative h-2 flex-1 overflow-hidden rounded-full bg-surface-border">
              <div
                className="absolute inset-y-0 left-0 bg-accent"
                style={{ width: `${(c.count / total) * 100}%` }}
              />
            </div>
            <span className="w-10 text-right font-mono text-2xs text-neutral-300">
              {c.count}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function AuditDiskSection() {
  const [open, setOpen] = useState(false);
  const auditQuery = useQuery({
    queryKey: auditDiskQueryKey,
    queryFn: () => api.auditDisk(),
    enabled: open,
  });

  const refetch = useMutation({
    mutationFn: () => api.auditDisk(),
    onSuccess: (data) => {
      // Cache directly so the useQuery sees the latest without extra round-trip.
      auditQuery.refetch();
      void data;
    },
  });

  return (
    <section>
      <div className="mb-2 flex items-baseline justify-between">
        <h2 className="text-label flex items-center gap-2">
          <Disc className="h-3 w-3 text-accent" />
          Disk ↔ DB reconciliation
        </h2>
        {!open ? (
          <button
            type="button"
            onClick={() => setOpen(true)}
            className="rounded border border-accent/40 px-2 py-1 text-2xs font-mono uppercase tracking-wider text-accent hover:bg-accent/10"
          >
            Run audit
          </button>
        ) : (
          <button
            type="button"
            onClick={() => refetch.mutate()}
            disabled={refetch.isPending || auditQuery.isFetching}
            className="inline-flex items-center gap-1 rounded border border-surface-border px-2 py-1 text-2xs font-mono uppercase tracking-wider text-neutral-300 disabled:opacity-60"
          >
            <Refresh className="h-3 w-3" />
            Refresh
          </button>
        )}
      </div>
      {!open ? (
        <div className="card rounded-md p-4 text-2xs text-neutral-600">
          Reads exported-track rows and checks the file exists on disk. Lists
          discrepancies. Read-only — never deletes.
        </div>
      ) : auditQuery.isLoading || refetch.isPending ? (
        <div className="card h-32 animate-pulse rounded-md" />
      ) : auditQuery.data ? (
        <AuditResults data={auditQuery.data} />
      ) : (
        <div className="card rounded-md p-4 text-sm text-signal-stop">
          Audit failed.
        </div>
      )}
    </section>
  );
}

function AuditResults({ data }: { data: DiskAuditResult }) {
  const free = data.library_disk_free_bytes;
  const total = data.library_disk_total_bytes;
  return (
    <div className="card divide-y divide-surface-border/50 rounded-md">
      <div className="grid grid-cols-2 gap-2 p-4 md:grid-cols-4">
        <Metric label="Exported (DB)" value={data.exported_tracks} />
        <Metric
          label="With Download row"
          value={data.exported_with_download}
        />
        <Metric label="Files on disk" value={data.files_on_disk} />
        <Metric
          label="Disk free"
          value={
            free != null && total != null
              ? `${formatGb(free)} / ${formatGb(total)}`
              : "—"
          }
        />
      </div>
      <div className="p-4">
        <h3 className="text-label mb-2 flex items-center gap-2">
          <AlertTriangle className="h-3 w-3 text-signal-warn" />
          Discrepancies · {data.discrepancies.length}
        </h3>
        {data.discrepancies.length === 0 ? (
          <p className="text-2xs text-neutral-500">
            Nothing to fix — DB and disk agree.
          </p>
        ) : (
          <ul className="space-y-2">
            {data.discrepancies.slice(0, 50).map((d) => (
              <li key={d.track_id} className="text-2xs">
                <div className="flex items-center gap-2">
                  <Pill tone="stop" mono>
                    {d.kind.replace(/_/g, " ")}
                  </Pill>
                  <span className="font-mono text-neutral-300">
                    {d.artist} — {d.title}
                  </span>
                </div>
                {d.file_path && (
                  <p className="ml-2 mt-0.5 truncate font-mono text-neutral-600">
                    {d.file_path}
                  </p>
                )}
              </li>
            ))}
            {data.discrepancies.length > 50 && (
              <li className="text-2xs text-neutral-600">
                … and {data.discrepancies.length - 50} more
              </li>
            )}
          </ul>
        )}
      </div>
    </div>
  );
}

function Metric({
  label,
  value,
}: {
  label: string;
  value: number | string;
}) {
  return (
    <div>
      <p className="text-2xs uppercase tracking-wider text-neutral-500">
        {label}
      </p>
      <p className="mt-1 font-mono text-2xl font-bold text-neutral-100">
        {value}
      </p>
    </div>
  );
}

function formatGb(bytes: number): string {
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}
