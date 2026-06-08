// Settings — connections, gear, EDITABLE runtime thresholds (Redis-backed),
// and read-only path/credential info.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import {
  api,
  configQueryKey,
  gearQueryKey,
  reviewQueryKey,
} from "@/api/client";
import type { ConfigValue } from "@/api/types";
import { Refresh, Settings as SettingsIcon } from "@/shared/icons";
import { Pill, StatusDot } from "@/shared/Pill";

export function Settings() {
  return (
    <div className="grid-bg min-h-full">
      <div className="mx-auto max-w-3xl space-y-6 p-6">
        <header className="flex items-center gap-2">
          <SettingsIcon className="h-5 w-5 text-accent" />
          <h1 className="text-xl font-bold tracking-tight text-neutral-100">
            Settings
          </h1>
        </header>

        <Section title="Connections">
          <ConnectionStatus />
        </Section>

        <Section title="Pipeline configuration">
          <ConfigList />
        </Section>

        <Section title="Runtime tunables (live, no restart needed)">
          <EditableThresholds />
        </Section>

        <Section title="Output paths (env-var, restart required to change)">
          <PathsList />
        </Section>
      </div>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2">
      <h2 className="text-label">{title}</h2>
      <div className="card rounded-md">{children}</div>
    </section>
  );
}

function Row({
  label,
  value,
  dot,
}: {
  label: string;
  value: React.ReactNode;
  dot?: React.ReactNode;
}) {
  return (
    <div className="flex items-center justify-between border-b border-surface-border/50 px-4 py-2.5 text-sm last:border-0">
      <span className="text-neutral-400">{label}</span>
      <div className="flex items-center gap-2 font-mono text-xs text-neutral-200">
        {dot}
        {value}
      </div>
    </div>
  );
}

function ConnectionStatus() {
  const { isSuccess: apiOk, isError: apiErr } = useQuery({
    queryKey: reviewQueryKey,
    queryFn: () => api.listReview(1),
    refetchInterval: 10_000,
  });
  const { data: gear } = useQuery({ queryKey: gearQueryKey, queryFn: api.getGear });

  return (
    <>
      <Row
        label="API + Postgres"
        dot={<StatusDot tone={apiErr ? "stop" : apiOk ? "go" : "dim"} />}
        value={apiErr ? "offline" : apiOk ? "live" : "checking…"}
      />
      <Row
        label="Redis (gear lever)"
        dot={<StatusDot tone={gear ? "go" : "dim"} />}
        value={gear ? "live" : "checking…"}
      />
      <Row
        label="Slskd ↔ Soulseek"
        dot={<StatusDot tone="dim" />}
        value="status not exposed via API yet"
      />
      <Row
        label="Spotify OAuth"
        dot={<StatusDot tone="dim" />}
        value="bootstrap via CLI"
      />
    </>
  );
}

function ConfigList() {
  const { data: gear } = useQuery({ queryKey: gearQueryKey, queryFn: api.getGear });
  return (
    <>
      <Row
        label="Current gear"
        value={<Pill tone="accent" mono>{gear?.gear ?? "?"}</Pill>}
      />
      <Row
        label="Hot lane cap"
        value={gear?.caps[gear.gear].hot ?? "?"}
      />
      <Row
        label="Cold lane cap"
        value={gear?.caps[gear.gear].cold ?? "?"}
      />
    </>
  );
}

function EditableThresholds() {
  const { data, isPending } = useQuery({
    queryKey: configQueryKey,
    queryFn: () => api.getConfig(),
  });
  if (isPending) {
    return <div className="h-32 animate-pulse" />;
  }
  if (!data?.items.length) {
    return (
      <p className="px-4 py-3 text-sm text-neutral-500">
        No editable settings exposed.
      </p>
    );
  }
  return (
    <>
      {data.items.map((c) => (
        <ConfigRow key={c.key} config={c} />
      ))}
    </>
  );
}

function ConfigRow({ config }: { config: ConfigValue }) {
  const qc = useQueryClient();
  const [draft, setDraft] = useState<string>(String(config.value));
  const [error, setError] = useState<string | null>(null);

  // Keep the local draft in sync when the server-side value changes (e.g.
  // another tab edited it). Skipping this would surface a stale value when
  // the query refetches.
  useEffect(() => {
    setDraft(String(config.value));
  }, [config.value]);

  const setMutation = useMutation({
    mutationFn: (val: number) => api.setConfig(config.key, val),
    onSuccess: () => {
      setError(null);
      qc.invalidateQueries({ queryKey: configQueryKey });
    },
    onError: (err: Error) => setError(err.message),
  });
  const resetMutation = useMutation({
    mutationFn: () => api.resetConfig(config.key),
    onSuccess: () => {
      setError(null);
      qc.invalidateQueries({ queryKey: configQueryKey });
    },
    onError: (err: Error) => setError(err.message),
  });

  const dirty = String(config.value) !== draft && draft.trim() !== "";

  const onSave = () => {
    const n = Number(draft);
    if (Number.isNaN(n)) {
      setError("not a number");
      return;
    }
    if (n < config.min_value || n > config.max_value) {
      setError(`must be between ${config.min_value} and ${config.max_value}`);
      return;
    }
    setMutation.mutate(n);
  };

  return (
    <div className="border-b border-surface-border/50 px-4 py-3 last:border-0">
      <div className="flex items-baseline justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="text-sm text-neutral-200">{config.label}</span>
            {config.is_overridden && (
              <Pill tone="warn" mono>
                override
              </Pill>
            )}
          </div>
          <p className="mt-1 text-2xs text-neutral-500">{config.description}</p>
          <p className="mt-1 text-2xs font-mono text-neutral-600">
            range {config.min_value}–{config.max_value}
            {config.unit ? ` ${config.unit}` : ""} · default {config.default}
          </p>
        </div>
        <div className="flex flex-col items-end gap-2">
          <div className="flex items-center gap-1">
            <input
              type="number"
              value={draft}
              min={config.min_value}
              max={config.max_value}
              step={config.kind === "int" ? 1 : "any"}
              onChange={(e) => {
                setDraft(e.target.value);
                setError(null);
              }}
              className="w-24 rounded border border-surface-border bg-surface-input px-2 py-1 text-right font-mono text-xs text-neutral-100 focus:border-accent focus:outline-none"
            />
            {config.unit && (
              <span className="text-2xs text-neutral-500">{config.unit}</span>
            )}
          </div>
          <div className="flex items-center gap-2">
            {config.is_overridden && (
              <button
                type="button"
                onClick={() => resetMutation.mutate()}
                disabled={resetMutation.isPending}
                className="inline-flex items-center gap-1 rounded border border-surface-border px-2 py-1 text-2xs font-mono uppercase tracking-wider text-neutral-300 hover:bg-surface-hover disabled:opacity-50"
              >
                <Refresh className="h-3 w-3" />
                Reset
              </button>
            )}
            <button
              type="button"
              onClick={onSave}
              disabled={!dirty || setMutation.isPending}
              className={
                "rounded px-3 py-1 text-2xs font-mono uppercase tracking-wider transition " +
                (dirty
                  ? "bg-accent text-black hover:bg-accent/90"
                  : "border border-surface-border text-neutral-500")
              }
            >
              {setMutation.isPending
                ? "Saving…"
                : setMutation.isSuccess && !dirty
                  ? "Saved ✓"
                  : "Save"}
            </button>
          </div>
        </div>
      </div>
      {error && (
        <p className="mt-2 text-2xs text-signal-stop">{error}</p>
      )}
    </div>
  );
}

function PathsList() {
  return (
    <>
      <Row label="Downloads" value="/downloads" />
      <Row label="Library" value="/library" />
      <Row label="Export" value="/export" />
      <Row label="Archive" value="/archive" />
    </>
  );
}
