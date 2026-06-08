// Reusable "Retry" button for failed/rejected/stuck tracks. POSTs to
// /tracks/{id}/retry which resets the track to DISCOVERED and re-emits
// track.discovered. On success, invalidates every bucket query so the
// UI catches up without a full reload.
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, reviewQueryKey, trackQueryKey } from "@/api/client";
import { ApiError } from "@/api/client";
import { BUCKETS } from "@/api/types";
import { Refresh } from "@/shared/icons";

interface Props {
  trackId: string;
  size?: "sm" | "md";
  onSuccess?: () => void;
}

export function RetryButton({ trackId, size = "sm", onSuccess }: Props) {
  const qc = useQueryClient();
  const mutation = useMutation({
    mutationFn: () => api.retryTrack(trackId),
    onSuccess: () => {
      for (const b of BUCKETS) {
        qc.invalidateQueries({ queryKey: trackQueryKey(b) });
      }
      qc.invalidateQueries({ queryKey: reviewQueryKey });
      onSuccess?.();
    },
  });

  const handleClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    mutation.mutate();
  };

  const tone = mutation.error
    ? "border border-signal-stop/40 text-signal-stop hover:bg-signal-stop/10"
    : "border border-accent/40 text-accent hover:bg-accent/10";

  const sizeClass =
    size === "md"
      ? "px-3 py-1.5 text-xs"
      : "px-2 py-1 text-2xs";

  const label = mutation.isPending
    ? "Retrying…"
    : mutation.isSuccess
      ? "Queued ✓"
      : mutation.error
        ? formatError(mutation.error)
        : "Retry";

  return (
    <button
      type="button"
      onClick={handleClick}
      disabled={mutation.isPending || mutation.isSuccess}
      title={mutation.error ? formatError(mutation.error) : "Reset + re-search this track"}
      className={
        "inline-flex items-center gap-1 rounded font-mono uppercase tracking-wider transition disabled:opacity-60 " +
        tone +
        " " +
        sizeClass
      }
    >
      <Refresh className={size === "md" ? "h-3.5 w-3.5" : "h-3 w-3"} />
      {label}
    </button>
  );
}

function formatError(err: unknown): string {
  if (err instanceof ApiError) {
    return err.status === 409 ? "Wrong state" : `Err ${err.status}`;
  }
  return "Error";
}
