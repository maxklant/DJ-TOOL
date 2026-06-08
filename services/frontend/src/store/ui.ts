import { create } from "zustand";

// Global UI state — view router, sidebar drawer toggle, selected playlist
// for the deep-dive page, selected review id for the inspector, log drawer
// open/close.
import type { Bucket, View } from "@/api/types";
import { EMPTY_FILTERS, type TrackFilters } from "@/shared/TrackFilterBar";

interface UiState {
  view: View;
  activeBucket: Bucket;
  sidebarOpen: boolean;
  logDrawerOpen: boolean;
  selectedReviewId: string | null;
  selectedPlaylistId: string | null;
  selectedTrackId: string | null;
  libraryPlaylistFilter: string | null;
  librarySearch: string;
  libraryFilters: TrackFilters;
  playlistFilters: TrackFilters;
  setView: (view: View) => void;
  setActiveBucket: (bucket: Bucket) => void;
  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;
  toggleLogDrawer: () => void;
  setLogDrawerOpen: (open: boolean) => void;
  openReviewDetail: (reviewId: string) => void;
  openPlaylist: (playlistId: string) => void;
  openTrack: (trackId: string) => void;
  setLibraryPlaylistFilter: (id: string | null) => void;
  setLibrarySearch: (q: string) => void;
  setLibraryFilters: (f: TrackFilters) => void;
  setPlaylistFilters: (f: TrackFilters) => void;
}

export const useUiStore = create<UiState>((set, get) => ({
  view: "home",
  activeBucket: "pending",
  sidebarOpen: false,
  logDrawerOpen: false,
  selectedReviewId: null,
  selectedPlaylistId: null,
  selectedTrackId: null,
  libraryPlaylistFilter: null,
  librarySearch: "",
  libraryFilters: EMPTY_FILTERS,
  playlistFilters: EMPTY_FILTERS,
  setView: (view) => set({ view }),
  setActiveBucket: (bucket) => set({ activeBucket: bucket }),
  toggleSidebar: () => set({ sidebarOpen: !get().sidebarOpen }),
  setSidebarOpen: (open) => set({ sidebarOpen: open }),
  toggleLogDrawer: () => set({ logDrawerOpen: !get().logDrawerOpen }),
  setLogDrawerOpen: (open) => set({ logDrawerOpen: open }),
  openReviewDetail: (reviewId) =>
    set({ view: "review-detail", selectedReviewId: reviewId }),
  openPlaylist: (playlistId) =>
    set({ view: "playlist", selectedPlaylistId: playlistId }),
  openTrack: (trackId) =>
    set({ view: "track-detail", selectedTrackId: trackId }),
  setLibraryPlaylistFilter: (id) => set({ libraryPlaylistFilter: id }),
  setLibrarySearch: (q) => set({ librarySearch: q }),
  setLibraryFilters: (f) => set({ libraryFilters: f }),
  setPlaylistFilters: (f) => set({ playlistFilters: f }),
}));
