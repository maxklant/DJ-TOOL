// Left navigation rail — Rekordbox-style. Primary nav + bucket list as
// the "Library" sub-section. (Per-playlist nav waits for a /playlists
// API endpoint; for now buckets are the secondary navigation.)
import { useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";

import { api, playlistsQueryKey, reviewQueryKey, trackQueryKey } from "@/api/client";
import { BUCKETS, BUCKET_LABELS, type Bucket, type PlaylistSummary } from "@/api/types";
import {
  Activity,
  Disc,
  Download,
  Flame,
  Home,
  Inbox,
  Library,
  ListMusic,
  Settings,
  Terminal,
  X,
} from "@/shared/icons";
import { StatusDot } from "@/shared/Pill";
import { bucketTone } from "@/shared/statusTone";
import { useUiStore } from "@/store/ui";

import type { View } from "@/api/types";

interface PrimaryItem {
  view: View;
  label: string;
  Icon: React.ComponentType<{ className?: string }>;
  shortcut?: string;
}

const PRIMARY: PrimaryItem[] = [
  { view: "home", label: "Home", Icon: Home, shortcut: "h" },
  { view: "library", label: "Library", Icon: Library, shortcut: "l" },
  { view: "collection", label: "Collection", Icon: Disc, shortcut: "c" },
  { view: "sets", label: "Sets", Icon: ListMusic, shortcut: "b" },
  { view: "wanted", label: "Wanted", Icon: Download, shortcut: "w" },
  { view: "review", label: "Review", Icon: Flame, shortcut: "r" },
  { view: "stats", label: "Stats", Icon: Activity },
  { view: "logs", label: "Logs", Icon: Terminal, shortcut: "g" },
  { view: "settings", label: "Settings", Icon: Settings, shortcut: "s" },
];

function PrimaryNav({ onClick }: { onClick?: () => void }) {
  const view = useUiStore((s) => s.view);
  const setView = useUiStore((s) => s.setView);
  const { data: reviewData } = useQuery({
    queryKey: reviewQueryKey,
    queryFn: () => api.listReview(50),
  });

  return (
    <nav aria-label="Primary" className="space-y-px">
      {PRIMARY.map(({ view: v, label, Icon, shortcut }) => {
        const isActive =
          v === view ||
          (v === "library" && view === "playlist") ||
          (v === "review" && view === "review-detail");
        const badgeCount = v === "review" ? reviewData?.total ?? 0 : 0;
        return (
          <button
            key={v}
            type="button"
            onClick={() => {
              setView(v);
              onClick?.();
            }}
            className={
              "group flex w-full items-center gap-3 rounded px-3 py-1.5 text-left transition " +
              (isActive
                ? "bg-accent/15 text-accent"
                : "text-neutral-400 hover:bg-surface-hover hover:text-neutral-100")
            }
          >
            <Icon className="h-4 w-4 shrink-0" />
            <span className="flex-1 text-sm font-medium">{label}</span>
            {badgeCount > 0 && (
              <span className="rounded bg-signal-warn/20 px-1.5 py-0.5 font-mono text-2xs font-bold text-signal-warn">
                {badgeCount}
              </span>
            )}
            {shortcut && (
              <kbd className="hidden font-mono text-2xs text-neutral-600 group-hover:text-neutral-400 sm:inline">
                {shortcut}
              </kbd>
            )}
          </button>
        );
      })}
    </nav>
  );
}

function BucketRow({ bucket, onClick }: { bucket: Bucket; onClick?: () => void }) {
  const view = useUiStore((s) => s.view);
  const activeBucket = useUiStore((s) => s.activeBucket);
  const setActiveBucket = useUiStore((s) => s.setActiveBucket);
  const setView = useUiStore((s) => s.setView);
  const { data } = useQuery({
    queryKey: trackQueryKey(bucket),
    queryFn: () => api.listTracks(bucket, 50),
  });
  const isActive = view === "library" && activeBucket === bucket;
  return (
    <button
      key={bucket}
      type="button"
      onClick={() => {
        setActiveBucket(bucket);
        setView("library");
        onClick?.();
      }}
      className={
        "flex w-full items-center justify-between gap-2 rounded px-3 py-1 text-left transition " +
        (isActive
          ? "bg-surface-hover text-neutral-100"
          : "text-neutral-400 hover:bg-surface-hover hover:text-neutral-200")
      }
    >
      <div className="flex items-center gap-2">
        <StatusDot tone={bucketTone(bucket)} />
        <span className="text-xs">{BUCKET_LABELS[bucket]}</span>
      </div>
      <span className="font-mono text-2xs text-neutral-500">
        {data?.total ?? 0}
      </span>
    </button>
  );
}

function PlaylistRow({
  playlist,
  onClick,
}: {
  playlist: PlaylistSummary;
  onClick?: () => void;
}) {
  const view = useUiStore((s) => s.view);
  const selectedPlaylistId = useUiStore((s) => s.selectedPlaylistId);
  const openPlaylist = useUiStore((s) => s.openPlaylist);
  const isActive = view === "playlist" && selectedPlaylistId === playlist.id;
  const done = playlist.counts.done;
  const total = playlist.counts.total;
  return (
    <button
      type="button"
      onClick={() => {
        openPlaylist(playlist.id);
        onClick?.();
      }}
      title={playlist.name}
      className={
        "flex w-full items-center justify-between gap-2 rounded px-3 py-1 text-left transition " +
        (isActive
          ? "bg-surface-hover text-neutral-100"
          : "text-neutral-400 hover:bg-surface-hover hover:text-neutral-200")
      }
    >
      <span className="truncate text-xs">{playlist.name}</span>
      <span className="shrink-0 font-mono text-2xs text-neutral-500">
        {done}/{total}
      </span>
    </button>
  );
}

function PlaylistsNav({ onClick }: { onClick?: () => void }) {
  const { data, isPending } = useQuery({
    queryKey: playlistsQueryKey,
    queryFn: () => api.listPlaylists(),
  });
  if (isPending) {
    return (
      <p className="px-3 py-1 text-2xs text-neutral-600">Loading…</p>
    );
  }
  const items = data?.items ?? [];
  if (items.length === 0) {
    return (
      <p className="px-3 py-1 text-2xs text-neutral-600">
        No playlists yet — import one from the topbar.
      </p>
    );
  }
  return (
    <nav aria-label="Playlists" className="space-y-px">
      {items.map((p) => (
        <PlaylistRow key={p.id} playlist={p} onClick={onClick} />
      ))}
    </nav>
  );
}

function SidebarBody({ onClick }: { onClick?: () => void }) {
  return (
    <>
      <div className="px-2 pb-3">
        <PrimaryNav onClick={onClick} />
      </div>
      <div className="px-2 pt-3">
        <div className="mb-1 flex items-center gap-2 px-3 text-label">
          <Activity className="h-3 w-3" />
          <span>Buckets</span>
        </div>
        <nav aria-label="Buckets" className="space-y-px">
          {BUCKETS.map((bucket) => (
            <BucketRow key={bucket} bucket={bucket} onClick={onClick} />
          ))}
        </nav>
      </div>
      <div className="px-2 pt-3">
        <div className="mb-1 flex items-center gap-2 px-3 text-label">
          <Inbox className="h-3 w-3" />
          <span>Playlists</span>
        </div>
        <PlaylistsNav onClick={onClick} />
      </div>
    </>
  );
}

export function Sidebar() {
  const open = useUiStore((s) => s.sidebarOpen);
  const setOpen = useUiStore((s) => s.setSidebarOpen);

  return (
    <>
      <aside className="hidden h-full w-56 shrink-0 border-r border-surface-border bg-surface-panel py-3 md:flex md:flex-col md:overflow-y-auto">
        <SidebarBody />
      </aside>

      <AnimatePresence>
        {open && (
          <>
            <motion.div
              key="scrim"
              className="fixed inset-0 z-40 bg-black/60 md:hidden"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.15 }}
              onClick={() => setOpen(false)}
              aria-hidden
            />
            <motion.aside
              key="drawer"
              className="fixed inset-y-0 left-0 z-50 flex w-64 max-w-[85vw] flex-col border-r border-surface-border bg-surface-panel py-3 md:hidden"
              initial={{ x: "-100%" }}
              animate={{ x: 0 }}
              exit={{ x: "-100%" }}
              transition={{ type: "spring", stiffness: 320, damping: 32 }}
              role="dialog"
              aria-label="Navigation drawer"
            >
              <div className="mb-2 flex items-center justify-between px-3">
                <div className="flex items-center gap-2 text-accent">
                  <Disc className="h-4 w-4" />
                  <span className="font-mono text-sm font-bold">dj-tool</span>
                </div>
                <button
                  type="button"
                  onClick={() => setOpen(false)}
                  aria-label="Close drawer"
                  className="rounded p-1 text-neutral-500 hover:bg-surface-hover hover:text-neutral-200"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <SidebarBody onClick={() => setOpen(false)} />
            </motion.aside>
          </>
        )}
      </AnimatePresence>
    </>
  );
}
