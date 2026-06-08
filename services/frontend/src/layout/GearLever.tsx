// Concurrency-gear segmented control. Compact for the top bar.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, gearQueryKey } from "@/api/client";
import { GEAR_VALUES, type Gear } from "@/api/types";

export function GearLever() {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: gearQueryKey, queryFn: api.getGear });

  const mutation = useMutation({
    mutationFn: (g: Gear) => api.setGear(g),
    onSuccess: (state) => qc.setQueryData(gearQueryKey, state),
  });

  const current = data?.gear ?? "normal";

  return (
    <div className="flex items-center gap-1.5">
      <span className="text-2xs uppercase tracking-wider text-neutral-500">Gear</span>
      <fieldset
        aria-label="Concurrency gear"
        className="inline-flex overflow-hidden rounded border border-surface-border bg-surface-input text-2xs font-mono"
      >
        <legend className="sr-only">Concurrency gear</legend>
        {GEAR_VALUES.map((gear) => {
          const active = current === gear;
          return (
            <button
              key={gear}
              type="button"
              onClick={() => mutation.mutate(gear)}
              disabled={mutation.isPending}
              aria-pressed={active}
              className={
                "px-2 py-1 uppercase tracking-wider transition " +
                (active
                  ? "bg-accent text-black"
                  : "text-neutral-400 hover:bg-surface-hover hover:text-neutral-200")
              }
            >
              {gear}
            </button>
          );
        })}
      </fieldset>
    </div>
  );
}
