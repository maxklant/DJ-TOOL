import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WantedItem } from "@/api/types";

vi.mock("@/api/client", async () => {
  const actual = await vi.importActual<typeof import("@/api/client")>("@/api/client");
  return {
    ...actual,
    api: {
      ...actual.api,
      listWanted: vi.fn(),
      addWanted: vi.fn(),
      patchWanted: vi.fn(),
      deleteWanted: vi.fn(),
      importFailedWanted: vi.fn(),
      matchWanted: vi.fn(),
    },
  };
});

import { ApiError, api } from "@/api/client";
import { Wanted, countByStatus } from "@/pages/Wanted";

const item = (id: string, status: WantedItem["status"], extra: Partial<WantedItem> = {}): WantedItem => ({
  id, artist: "Fred again..", title: `Track ${id}`, notes: null, url: null, origin: "manual", status,
  created_at: "2026-12-17T00:00:00Z", found_at: null,
  links: [{ label: "Beatport", url: "https://www.beatport.com/search?q=x" }],
  library_track: null, ...extra,
});

function wrap(node: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{node}</QueryClientProvider>;
}

describe("countByStatus", () => {
  it("counts per status", () => {
    expect(countByStatus([item("1", "wanted"), item("2", "found"), item("3", "wanted")]))
      .toEqual({ wanted: 2, found: 1, dropped: 0 });
  });
});

describe("Wanted page", () => {
  beforeEach(() => {
    vi.mocked(api.listWanted).mockReset().mockResolvedValue([
      item("a", "wanted", { url: "https://hypeddit.com/abc", origin: "pipeline" }),
      item("b", "found"),
    ]);
    vi.mocked(api.addWanted).mockReset().mockResolvedValue(item("c", "wanted"));
    vi.mocked(api.patchWanted).mockReset().mockResolvedValue(item("a", "dropped"));
    vi.mocked(api.importFailedWanted).mockReset().mockResolvedValue({ added: 4, found: 1 });
  });

  it("shows wanted tracks with search links opening in a new tab", async () => {
    render(wrap(<Wanted />));
    expect(await screen.findByText(/Track a/)).toBeInTheDocument();
    expect(screen.queryByText(/Track b/)).not.toBeInTheDocument();
    const beatport = screen.getByRole("link", { name: "Beatport" });
    expect(beatport).toHaveAttribute("target", "_blank");
    expect(beatport).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByRole("link", { name: "Open link" })).toHaveAttribute("href", "https://hypeddit.com/abc");
    fireEvent.click(screen.getByRole("button", { name: /^Found/ }));
    expect(await screen.findByText(/Track b/)).toBeInTheDocument();
  });

  it("adds a track and drops one", async () => {
    render(wrap(<Wanted />));
    await screen.findByText(/Track a/);
    fireEvent.change(screen.getByLabelText("Artist"), { target: { value: "Tiësto" } });
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Lethal Industry" } });
    fireEvent.click(screen.getByRole("button", { name: "Add to wanted list" }));
    await waitFor(() =>
      expect(api.addWanted).toHaveBeenCalledWith({ artist: "Tiësto", title: "Lethal Industry", url: null, notes: null }),
    );
    fireEvent.click(screen.getByRole("button", { name: /^Drop: / }));
    await waitFor(() => expect(api.patchWanted).toHaveBeenCalledWith("a", { status: "dropped" }));
  });

  it("explains a duplicate and reports an import", async () => {
    vi.mocked(api.addWanted).mockRejectedValue(new ApiError(409, "already on the wanted list"));
    render(wrap(<Wanted />));
    await screen.findByText(/Track a/);
    fireEvent.change(screen.getByLabelText("Artist"), { target: { value: "Fred again.." } });
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Track a" } });
    fireEvent.click(screen.getByRole("button", { name: "Add to wanted list" }));
    expect(await screen.findByText("That track is already on the list.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Import failed pipeline tracks" }));
    expect(await screen.findByRole("status")).toHaveTextContent("4 failed pipeline tracks added, 1 already in the library.");
  });
});
