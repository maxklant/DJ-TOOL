// Top status bar — fixed height, breadcrumb on the left, system controls
// on the right. Rekordbox-style: thin, dense, signal-status visible.
import { GearLever } from "@/layout/GearLever";
import { PlaylistImporter } from "@/layout/PlaylistImporter";
import { SystemStatus } from "@/layout/SystemStatus";
import { Disc, Menu } from "@/shared/icons";
import { useUiStore } from "@/store/ui";

import type { View } from "@/api/types";

const BREADCRUMB: Record<View, string> = {
  home: "Home",
  library: "Library",
  collection: "Collection",
  sets: "Sets",
  wanted: "Wanted",
  playlist: "Playlist",
  review: "Review queue",
  "review-detail": "Review · Inspector",
  "track-detail": "Track · Inspector",
  settings: "Settings",
  logs: "Logs",
  stats: "Stats",
};

export function TopBar() {
  const view = useUiStore((s) => s.view);
  const setView = useUiStore((s) => s.setView);
  const toggleSidebar = useUiStore((s) => s.toggleSidebar);

  return (
    <header className="sticky top-0 z-30 flex h-12 shrink-0 items-center justify-between border-b border-surface-border bg-surface-panel/95 backdrop-blur">
      <div className="flex h-full items-center">
        <button
          type="button"
          onClick={toggleSidebar}
          aria-label="Toggle sidebar"
          className="flex h-full items-center px-3 text-neutral-400 hover:bg-surface-hover hover:text-neutral-100 md:hidden"
        >
          <Menu className="h-4 w-4" />
        </button>
        <button
          type="button"
          onClick={() => setView("home")}
          className="flex h-full items-center gap-2 border-r border-surface-border px-4 text-accent transition hover:bg-surface-hover"
        >
          <Disc className="h-4 w-4" />
          <span className="font-mono text-sm font-bold tracking-tight text-neutral-100">
            <span className="text-accent">dj</span>-tool
          </span>
        </button>
        <div className="flex h-full items-center gap-1.5 px-4 text-2xs uppercase tracking-[0.18em] text-neutral-500">
          <span>▸</span>
          <span className="text-neutral-300">{BREADCRUMB[view]}</span>
        </div>
      </div>
      <div className="flex h-full items-center gap-2 px-3">
        <PlaylistImporter />
        <div className="h-6 w-px bg-surface-border" />
        <SystemStatus />
        <div className="h-6 w-px bg-surface-border" />
        <GearLever />
      </div>
    </header>
  );
}
