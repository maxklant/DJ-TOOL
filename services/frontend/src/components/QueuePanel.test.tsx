import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { BUCKETS, type TrackList } from "@/api/types";
import { QueuePanel } from "@/components/QueuePanel";

// Module-level mock so calls flow through the QueuePanel's import seamlessly.
vi.mock("@/api/client", async () => {
  const actual = await vi.importActual<typeof import("@/api/client")>("@/api/client");
  return {
    ...actual,
    api: {
      ...actual.api,
      listTracks: vi.fn<(...args: unknown[]) => Promise<TrackList>>(),
    },
  };
});

import { api } from "@/api/client";

const listTracks = api.listTracks as unknown as ReturnType<
  typeof vi.fn<(...args: unknown[]) => Promise<TrackList>>
>;

function withProviders(node: React.ReactNode) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return <QueryClientProvider client={qc}>{node}</QueryClientProvider>;
}

describe("QueuePanel", () => {
  beforeEach(() => {
    listTracks.mockReset();
  });

  afterEach(() => {
    listTracks.mockReset();
  });

  it("shows the bucket label and item count", async () => {
    listTracks.mockResolvedValue({
      bucket: "pending",
      total: 2,
      items: [
        {
          id: "11111111-1111-1111-1111-111111111111",
          artist: "Deadmau5",
          title: "Strobe",
          status: "discovered",
          duration_ms: 600_000,
          created_at: "2026-05-12T12:00:00Z",
          bucket: "pending",
          review_reason: null,
          bpm: null,
          camelot_key: null,
          playlist_id: null,
        },
        {
          id: "22222222-2222-2222-2222-222222222222",
          artist: "Madeon",
          title: "Pop Culture",
          status: "discovered",
          duration_ms: 220_000,
          created_at: "2026-05-12T12:01:00Z",
          bucket: "pending",
          review_reason: null,
          bpm: null,
          camelot_key: null,
          playlist_id: null,
        },
      ],
    });

    render(withProviders(<QueuePanel bucket="pending" />));

    await waitFor(() => {
      expect(screen.getByTestId("count-pending")).toHaveTextContent("2");
    });
    expect(screen.getByText("Strobe")).toBeInTheDocument();
    expect(screen.getByText("Pop Culture")).toBeInTheDocument();
  });

  it("renders the empty state when the bucket has no items", async () => {
    listTracks.mockResolvedValue({ bucket: "done", total: 0, items: [] });

    render(withProviders(<QueuePanel bucket="done" />));

    await waitFor(() => {
      expect(screen.getByText("Empty")).toBeInTheDocument();
    });
  });

  it("renders all five bucket labels when one panel is rendered per bucket", async () => {
    listTracks.mockResolvedValue({ bucket: "pending", total: 0, items: [] });

    for (const bucket of BUCKETS) {
      const { unmount } = render(withProviders(<QueuePanel bucket={bucket} />));
      const labels: Record<string, string> = {
        pending: "Pending",
        in_progress: "In progress",
        review: "Review",
        failed: "Failed",
        done: "Done",
      };
      expect(screen.getByRole("heading", { name: labels[bucket] })).toBeInTheDocument();
      unmount();
    }
  });

  it("shows the review reason chip for review-bucket items", async () => {
    listTracks.mockResolvedValue({
      bucket: "review",
      total: 1,
      items: [
        {
          id: "33333333-3333-3333-3333-333333333333",
          artist: "Eric Prydz",
          title: "Opus",
          status: "scored",
          duration_ms: 540_000,
          created_at: "2026-05-12T12:02:00Z",
          bucket: "review",
          review_reason: "confidence_gap",
          bpm: null,
          camelot_key: null,
          playlist_id: null,
        },
      ],
    });

    render(withProviders(<QueuePanel bucket="review" />));

    await waitFor(() => {
      expect(screen.getByText("confidence_gap")).toBeInTheDocument();
    });
  });
});
