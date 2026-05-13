import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import { SwipeCard } from "@/review/SwipeCard";
import type { ReviewItem } from "@/api/types";

const item: ReviewItem = {
  review_id: "r-1",
  track_id: "t-1",
  artist: "Avicii",
  title: "Levels",
  duration_ms: 210_000,
  mix_type: "Extended",
  reason: "confidence_gap",
  status: "pending",
  queued_at: new Date().toISOString(),
  score: 92,
  candidate: {
    id: "c-1",
    uploader: "fineuploader",
    filename: "Avicii - Levels (Extended Mix).flac",
    bitrate: 1000,
    codec: "flac",
    score: 92,
    confidence: 0.8,
  },
};

describe("SwipeCard", () => {
  it("renders artist, title, mix type, score, file info", () => {
    render(
      <SwipeCard
        item={item}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onArchive={vi.fn()}
      >
        <div data-testid="player-slot" />
      </SwipeCard>,
    );
    expect(screen.getByText("Avicii")).toBeInTheDocument();
    expect(screen.getByText("Levels")).toBeInTheDocument();
    expect(screen.getByText("Extended")).toBeInTheDocument();
    expect(screen.getByText("92")).toBeInTheDocument();
    expect(screen.getByText(/fineuploader/i)).toBeInTheDocument();
    // Codec span is independently surfaced (separate from the filename text).
    expect(screen.getByTestId("codec")).toHaveTextContent("flac");
    expect(screen.getByTestId("player-slot")).toBeInTheDocument();
  });

  it("renders artist-initials placeholder for cover art", () => {
    render(
      <SwipeCard
        item={item}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onArchive={vi.fn()}
      >
        <div />
      </SwipeCard>,
    );
    expect(screen.getByTestId("cover-placeholder")).toHaveTextContent("AV");
  });

  it("renders explicit approve/reject/archive action buttons", () => {
    const onApprove = vi.fn();
    const onReject = vi.fn();
    const onArchive = vi.fn();
    render(
      <SwipeCard
        item={item}
        onApprove={onApprove}
        onReject={onReject}
        onArchive={onArchive}
      >
        <div />
      </SwipeCard>,
    );
    screen.getByRole("button", { name: /approve/i }).click();
    screen.getByRole("button", { name: /reject/i }).click();
    screen.getByRole("button", { name: /archive/i }).click();
    expect(onApprove).toHaveBeenCalledTimes(1);
    expect(onReject).toHaveBeenCalledTimes(1);
    expect(onArchive).toHaveBeenCalledTimes(1);
  });
});
