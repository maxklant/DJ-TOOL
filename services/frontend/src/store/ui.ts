import { create } from "zustand";

// UI state that doesn't belong on the server: sidebar drawer open/close on
// mobile, which queue panel is the active one in the stacked-below-lg
// layout, and which top-level view is mounted (dashboard vs review).

import type { Bucket, View } from "@/api/types";

interface UiState {
  sidebarOpen: boolean;
  activeBucket: Bucket;
  view: View;
  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;
  setActiveBucket: (bucket: Bucket) => void;
  setView: (view: View) => void;
}

export const useUiStore = create<UiState>((set, get) => ({
  sidebarOpen: false,
  activeBucket: "pending",
  view: "dashboard",
  toggleSidebar: () => set({ sidebarOpen: !get().sidebarOpen }),
  setSidebarOpen: (open) => set({ sidebarOpen: open }),
  setActiveBucket: (bucket) => set({ activeBucket: bucket }),
  setView: (view) => set({ view }),
}));
