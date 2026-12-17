import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { LibraryTrack, SetDetail } from "@/api/types";

vi.mock("@/api/client", async () => {
  const actual = await vi.importActual<typeof import("@/api/client")>("@/api/client");
  return {
    ...actual,
    api: {
      ...actual.api,
      listSets: vi.fn(),
      createSet: vi.fn(),
      getSet: vi.fn(),
      putSetTracks: vi.fn(),
      deleteSet: vi.fn(),
      getSetSuggestions: vi.fn(),
      importRekordbox: vi.fn(),
      listLibrary: vi.fn(),
      listLibraryGenres: vi.fn(),
    },
  };
});

import { api } from "@/api/client";
import { Sets, importSummaryText, transitionText } from "@/pages/Sets";

const t = (id: string, title: string, key: string | null, bpm: number | null): LibraryTrack => ({
  id, rel_path: `T/${title}.flac`, artist: "A", title, genre: "Techno", folder_genre: "Techno",
  bpm, camelot_key: key, key_source: "tag", duration_ms: 300_000, codec: "flac",
  bitrate_kbps: 900, first_seen_at: null, missing: false,
});

const detail = (tracks: LibraryTrack[]): SetDetail => ({
  id: "s1", name: "Zaterdag", notes: null, duration_ms: tracks.length * 300_000,
  tracks: tracks.map((tr, i) => ({
    position: i, track: tr,
    transition: i ? { key_relation: "adjacent", bpm_delta_pct: 0.8, halftime: false, key_unknown: false } : null,
  })),
});

function wrap(node: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{node}</QueryClientProvider>;
}

describe("transitionText", () => {
  it("describes key relation and tempo change", () => {
    expect(transitionText({ key_relation: "same", bpm_delta_pct: 1.6, halftime: false, key_unknown: false }))
      .toBe("same key · +1.6%");
    expect(transitionText({ key_relation: null, bpm_delta_pct: -0.5, halftime: true, key_unknown: false }))
      .toBe("key clash · -0.5% (½×)");
    expect(transitionText({ key_relation: null, bpm_delta_pct: null, halftime: false, key_unknown: true }))
      .toBe("key ? · bpm ?");
  });
});

describe("Sets page", () => {
  beforeEach(() => {
    const a = t("a", "Start", "8A", 128);
    const b = t("b", "Next", "9A", 129);
    vi.mocked(api.listSets).mockReset().mockResolvedValue([
      { id: "s1", name: "Zaterdag", track_count: 2, duration_ms: 600_000, updated_at: "2026-12-17T00:00:00Z" },
    ]);
    vi.mocked(api.getSet).mockReset().mockResolvedValue(detail([a, b]));
    vi.mocked(api.putSetTracks).mockReset().mockImplementation(async (_id, ids) =>
      detail(ids.map((i) => (i === "a" ? a : i === "b" ? b : t(i, "Added", "8A", 128)))),
    );
    vi.mocked(api.getSetSuggestions).mockReset().mockResolvedValue([
      { track: t("c", "Suggested", "9A", 130), transition: { key_relation: "same", bpm_delta_pct: 0.8, halftime: false, key_unknown: false }, score: 0.95 },
    ]);
    vi.mocked(api.listLibraryGenres).mockReset().mockResolvedValue([]);
    vi.mocked(api.listLibrary).mockReset().mockResolvedValue({ total: 0, items: [] });
  });

  it("shows the set with transitions and adds a suggestion at the end", async () => {
    render(wrap(<Sets />));
    expect(await screen.findByText("Start")).toBeInTheDocument();
    expect(screen.getByText(/±1 · \+0\.8%/)).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Add Suggested" }));
    await waitFor(() => expect(api.putSetTracks).toHaveBeenCalledWith("s1", ["a", "b", "c"]));
  });

  it("moves a track up", async () => {
    render(wrap(<Sets />));
    await screen.findByText("Next");
    fireEvent.click(screen.getAllByRole("button", { name: "Move up" })[1]);
    await waitFor(() => expect(api.putSetTracks).toHaveBeenCalledWith("s1", ["b", "a"]));
  });

  it("links the Rekordbox XML export for the set and for all sets", async () => {
    render(wrap(<Sets />));
    await screen.findByText("Start");
    expect(screen.getByRole("link", { name: /^Rekordbox XML$/ })).toHaveAttribute("href", "/api/sets/s1/rekordbox.xml");
    expect(screen.getByRole("link", { name: /All sets/ })).toHaveAttribute("href", "/api/sets/export/rekordbox.xml");
  });

  it("imports a Rekordbox XML and shows what was found", async () => {
    vi.mocked(api.importRekordbox).mockResolvedValue({
      playlists: [{ name: "Gigs / Zaterdag", set_id: "s1", created: true, tracks: 3, matched: 2, truncated: false }],
      tracks_total: 3, tracks_matched: 2, missing_total: 1,
      missing: [{ artist: "Nobody", title: "Gone", location: "C:/Users/maxkl/Music/gone.mp3", playlists: ["Gigs / Zaterdag"] }],
      wanted_added: 0,
    });
    render(wrap(<Sets />));
    await screen.findByText("Start");
    const button = screen.getByRole("button", { name: "Import playlists" });
    expect(button).toBeDisabled();
    const file = new File(["<DJ_PLAYLISTS/>"], "rekordbox.xml", { type: "text/xml" });
    fireEvent.change(screen.getByLabelText("Rekordbox XML file"), { target: { files: [file] } });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(button);
    await waitFor(() => expect(api.importRekordbox).toHaveBeenCalledWith(file, true));
    expect(await screen.findByText("1 playlists → 1 sets · 2 of 3 tracks found on the NAS")).toBeInTheDocument();
    expect(screen.getByText("1 not on the NAS")).toBeInTheDocument();
  });
});

describe("importSummaryText", () => {
  it("mentions wanted additions only when there are any", () => {
    const base = { playlists: [], tracks_total: 10, tracks_matched: 9, missing_total: 1, missing: [], wanted_added: 0 };
    expect(importSummaryText(base)).toBe("0 playlists → 0 sets · 9 of 10 tracks found on the NAS");
    expect(importSummaryText({ ...base, wanted_added: 1 })).toContain("1 added to Wanted");
  });
});
