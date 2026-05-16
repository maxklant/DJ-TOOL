import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { SpotifyIngestResponse } from "@/api/types";
import { PlaylistImporter } from "@/components/PlaylistImporter";

vi.mock("@/api/client", async () => {
  const actual = await vi.importActual<typeof import("@/api/client")>("@/api/client");
  return {
    ...actual,
    api: {
      ...actual.api,
      ingestSpotify: vi.fn<
        (playlist: string) => Promise<SpotifyIngestResponse>
      >(),
    },
  };
});

import { ApiError, api } from "@/api/client";

const ingestSpotify = api.ingestSpotify as unknown as ReturnType<
  typeof vi.fn<(playlist: string) => Promise<SpotifyIngestResponse>>
>;

function withProviders(node: React.ReactNode) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={qc}>{node}</QueryClientProvider>;
}

describe("PlaylistImporter", () => {
  beforeEach(() => {
    ingestSpotify.mockReset();
  });
  afterEach(() => {
    ingestSpotify.mockReset();
  });

  it("disables submit when the input is empty", () => {
    render(withProviders(<PlaylistImporter />));
    const btn = screen.getByRole("button", { name: /import playlist/i });
    expect(btn).toBeDisabled();
  });

  it("calls the api with the trimmed playlist value", async () => {
    ingestSpotify.mockResolvedValue({
      playlist_id: "11111111-1111-1111-1111-111111111111",
      spotify_id: "37i9dQZF1DXcBWIGoYBM5M",
      name: "Test Mix",
      track_count: 5,
      new_track_count: 5,
      snapshot_changed: true,
      emitted_events: 6,
    });

    render(withProviders(<PlaylistImporter />));
    const input = screen.getByLabelText(/spotify playlist/i) as HTMLInputElement;
    fireEvent.change(input, {
      target: { value: "  spotify:playlist:37i9dQZF1DXcBWIGoYBM5M  " },
    });
    fireEvent.click(screen.getByRole("button", { name: /import playlist/i }));

    await waitFor(() => {
      expect(ingestSpotify).toHaveBeenCalledWith(
        "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M",
      );
    });
  });

  it("shows the playlist name + counts on success", async () => {
    ingestSpotify.mockResolvedValue({
      playlist_id: "11111111-1111-1111-1111-111111111111",
      spotify_id: "X",
      name: "EDM Workout",
      track_count: 12,
      new_track_count: 4,
      snapshot_changed: true,
      emitted_events: 5,
    });

    render(withProviders(<PlaylistImporter />));
    fireEvent.change(screen.getByLabelText(/spotify playlist/i), {
      target: { value: "X1234567890123456789012" },
    });
    fireEvent.click(screen.getByRole("button", { name: /import playlist/i }));

    await waitFor(() => {
      expect(screen.getByText("EDM Workout")).toBeInTheDocument();
    });
    expect(screen.getByText(/4 new \/ 12 tracks/i)).toBeInTheDocument();
  });

  it("shows the FastAPI detail message on error", async () => {
    ingestSpotify.mockRejectedValue(
      new ApiError(401, "no spotify tokens at ./data/spotify_tokens.json; run `python -m app.cli auth-url`"),
    );

    render(withProviders(<PlaylistImporter />));
    fireEvent.change(screen.getByLabelText(/spotify playlist/i), {
      target: { value: "X1234567890123456789012" },
    });
    fireEvent.click(screen.getByRole("button", { name: /import playlist/i }));

    await waitFor(() => {
      expect(screen.getByText(/import failed/i)).toBeInTheDocument();
    });
    expect(
      screen.getByText(/no spotify tokens at/i),
    ).toBeInTheDocument();
  });
});
