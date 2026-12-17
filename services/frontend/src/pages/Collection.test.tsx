import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { LibraryTrack } from "@/api/types";

vi.mock("@/api/client", async () => {
  const actual = await vi.importActual<typeof import("@/api/client")>("@/api/client");
  return {
    ...actual,
    api: {
      ...actual.api,
      listLibrary: vi.fn(),
      listLibraryGenres: vi.fn(),
      getLibraryStatus: vi.fn(),
      requestLibraryScan: vi.fn(),
    },
  };
});

import { api } from "@/api/client";
import { Collection, CollectionTable } from "@/pages/Collection";

const track = (over: Partial<LibraryTrack> = {}): LibraryTrack => ({
  id: "t1",
  rel_path: "Techno/Charlotte de Witte - Doppler.flac",
  artist: "Charlotte de Witte",
  title: "Doppler",
  genre: "Techno",
  folder_genre: "Techno",
  bpm: 133,
  camelot_key: "8A",
  duration_ms: 362_000,
  codec: "flac",
  bitrate_kbps: 900,
  first_seen_at: null,
  missing: false,
  ...over,
});

function withProviders(node: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{node}</QueryClientProvider>;
}

describe("CollectionTable", () => {
  it("shows BPM, key, genre, format and length, and plays on click", () => {
    const onPlay = vi.fn();
    render(
      <CollectionTable
        tracks={[track(), track({ id: "t2", codec: "mp3", bitrate_kbps: 320, title: "Two" })]}
        loading={false}
        playingId={null}
        onPlay={onPlay}
      />,
    );
    expect(screen.getByText("Doppler")).toBeInTheDocument();
    expect(screen.getAllByText("8A")).toHaveLength(2);
    expect(screen.getByText("FLAC")).toBeInTheDocument();
    expect(screen.getByText("MP3 320")).toBeInTheDocument();
    expect(screen.getAllByText("6:02")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: /play charlotte de witte - doppler/i }));
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ id: "t1" }));
  });

  it("shows an empty state", () => {
    render(<CollectionTable tracks={[]} loading={false} playingId={null} onPlay={() => {}} />);
    expect(screen.getByText(/no tracks match/i)).toBeInTheDocument();
  });
});

describe("Collection page", () => {
  beforeEach(() => {
    vi.mocked(api.listLibrary).mockReset().mockResolvedValue({ total: 1, items: [track()] });
    vi.mocked(api.listLibraryGenres).mockReset().mockResolvedValue([{ genre: "Techno", count: 1 }]);
    vi.mocked(api.getLibraryStatus).mockReset().mockResolvedValue({
      state: "klaar", started_at: null, finished_at: "2026-12-17T01:00:00Z",
      files: 1, changed: 1, missing: 0, message: null, total_tracks: 1,
    });
    vi.mocked(api.requestLibraryScan).mockReset().mockResolvedValue({ requested: true });
  });

  it("loads tracks and filters by genre", async () => {
    render(withProviders(<Collection />));
    expect(await screen.findByText("Doppler")).toBeInTheDocument();
    await screen.findByRole("option", { name: "Techno (1)" });
    fireEvent.change(screen.getByLabelText("Genre"), { target: { value: "Techno" } });
    await waitFor(() =>
      expect(api.listLibrary).toHaveBeenLastCalledWith(expect.objectContaining({ genre: "Techno", offset: 0 })),
    );
  });

  it("asks the server to scan", async () => {
    render(withProviders(<Collection />));
    fireEvent.click(await screen.findByRole("button", { name: /scan now/i }));
    await waitFor(() => expect(api.requestLibraryScan).toHaveBeenCalled());
  });
});
