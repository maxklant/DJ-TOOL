// Small heartbeat indicator — green pulse when WebSocket is live, red when
// disconnected. Sits in the top bar between importer and gear.
import { useQuery } from "@tanstack/react-query";

import { api, reviewQueryKey } from "@/api/client";
import { StatusDot } from "@/shared/Pill";

export function SystemStatus() {
  // Reuse the review-list query as a tacit health-check — if it succeeds,
  // the API+DB are alive; if it fails, the dot goes red.
  const { isSuccess, isError } = useQuery({
    queryKey: reviewQueryKey,
    queryFn: () => api.listReview(1),
    refetchInterval: 15_000,
  });

  const tone = isError ? "stop" : isSuccess ? "go" : "dim";
  const label = isError ? "API offline" : isSuccess ? "live" : "…";

  return (
    <div className="flex items-center gap-1.5">
      <StatusDot tone={tone} pulse={tone === "go"} />
      <span className="text-2xs uppercase tracking-wider text-neutral-500">{label}</span>
    </div>
  );
}
