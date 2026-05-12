import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, gearQueryKey } from "@/api/client";
import { GEAR_VALUES, type Gear } from "@/api/types";

// Backend convention: `system:gear` Redis key drives worker concurrency caps.
// V1 dashboard writes it manually; workers re-read every tick.

export function GearLever() {
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: gearQueryKey,
    queryFn: api.getGear,
  });

  const mutation = useMutation({
    mutationFn: (g: Gear) => api.setGear(g),
    onSuccess: (state) => {
      qc.setQueryData(gearQueryKey, state);
    },
  });

  const current = data?.gear ?? "normal";

  return (
    <fieldset
      className="inline-flex items-center rounded-md border border-neutral-300 bg-white p-0.5 text-xs font-medium dark:border-neutral-700 dark:bg-neutral-900"
      aria-label="Concurrency gear"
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
              "rounded px-2 py-1 capitalize transition " +
              (active
                ? "bg-accent text-white shadow-sm"
                : "text-neutral-700 hover:bg-neutral-100 dark:text-neutral-300 dark:hover:bg-neutral-800")
            }
          >
            {gear}
          </button>
        );
      })}
    </fieldset>
  );
}
