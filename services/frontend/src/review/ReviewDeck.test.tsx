import { beforeEach, describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { ReviewDeck } from "@/review/ReviewDeck";
import { useReviewDeckStore } from "@/review/store";
import { useGlobalShortcuts } from "@/hooks/useShortcuts";
import { useShortcutStore } from "@/store/shortcuts";

vi.mock("@/api/client", () => {
  const item = {
    review_id: "r-1",
    track_id: "t-1",
    artist: "Daft Punk",
    title: "One More Time",
    duration_ms: 320_000,
    mix_type: "Original",
    reason: "confidence_gap",
    status: "pending",
    queued_at: new Date().toISOString(),
    score: 88,
    candidate: { id: "c-1", uploader: "u", filename: "f.flac", bitrate: 1000, codec: "flac", score: 88, confidence: 0.7 },
  };
  const item2 = { ...item, review_id: "r-2", track_id: "t-2", artist: "Justice", title: "D.A.N.C.E." };
  return {
    api: {
      listReview: vi.fn().mockResolvedValue({ total: 2, items: [item, item2] }),
      approveReview: vi.fn().mockResolvedValue({ review_id: "r-1", decision: "approved", next_review_id: null, track_status: "scored" }),
      rejectReview: vi.fn().mockResolvedValue({ review_id: "r-1", decision: "rejected", next_review_id: null, track_status: "rejected" }),
      archiveReview: vi.fn().mockResolvedValue({ review_id: "r-1", decision: "archived", next_review_id: null, track_status: "scored" }),
      waveformUrl: (id: string) => `/api/tracks/${id}/waveform`,
      audioUrl: (id: string) => `/api/tracks/${id}/audio`,
      spectrogramUrl: (id: string) => `/api/tracks/${id}/spectrogram`,
    },
    reviewQueryKey: ["review", "list"] as const,
    trackQueryKey: (b: string) => ["tracks", b],
    reviewDetailQueryKey: (id: string) => ["review", "detail", id],
    gearQueryKey: ["system", "gear"] as const,
  };
});

vi.mock("@/review/WaveformPlayer", () => ({
  WaveformPlayer: ({ trackId }: { trackId: string }) => (
    <div data-testid="waveform-mock">{trackId}</div>
  ),
}));
vi.mock("@/review/SpectrogramPanel", () => ({
  SpectrogramPanel: () => <div data-testid="spectrogram-mock" />,
}));

function GlobalShortcutsBoot() {
  useGlobalShortcuts();
  return null;
}

function wrap(node: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <GlobalShortcutsBoot />
      {node}
    </QueryClientProvider>
  );
}

beforeEach(() => {
  useReviewDeckStore.setState({ index: 0 });
  // Reset the shortcut registry between tests so prior registrations don't bleed.
  useShortcutStore.setState({ registry: new Map() });
});

describe("ReviewDeck", () => {
  it("renders the first review card after data loads", async () => {
    render(wrap(<ReviewDeck />));
    expect(await screen.findByText("Daft Punk")).toBeInTheDocument();
    expect(screen.getByText("One More Time")).toBeInTheDocument();
  });

  it("ArrowRight triggers approve and advances the deck", async () => {
    const { api } = await import("@/api/client");
    render(wrap(<ReviewDeck />));
    await screen.findByText("Daft Punk");
    fireEvent.keyDown(window, { key: "ArrowRight" });
    await waitFor(() => expect(api.approveReview).toHaveBeenCalledWith("r-1"));
    await waitFor(() => expect(screen.getByText("Justice")).toBeInTheDocument());
  });

  it("ArrowLeft triggers reject", async () => {
    const { api } = await import("@/api/client");
    render(wrap(<ReviewDeck />));
    await screen.findByText("Daft Punk");
    fireEvent.keyDown(window, { key: "ArrowLeft" });
    await waitFor(() => expect(api.rejectReview).toHaveBeenCalledWith("r-1"));
  });

  it("ArrowUp triggers archive", async () => {
    const { api } = await import("@/api/client");
    render(wrap(<ReviewDeck />));
    await screen.findByText("Daft Punk");
    fireEvent.keyDown(window, { key: "ArrowUp" });
    await waitFor(() => expect(api.archiveReview).toHaveBeenCalledWith("r-1"));
  });

  it("'n' advances and 'p' retreats the deck without mutating", async () => {
    render(wrap(<ReviewDeck />));
    await screen.findByText("Daft Punk");
    fireEvent.keyDown(window, { key: "n" });
    await waitFor(() => expect(screen.getByText("Justice")).toBeInTheDocument());
    fireEvent.keyDown(window, { key: "p" });
    await waitFor(() => expect(screen.getByText("Daft Punk")).toBeInTheDocument());
  });
});
