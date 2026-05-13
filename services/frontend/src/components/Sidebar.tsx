import { AnimatePresence, motion } from "framer-motion";

import { BUCKETS, BUCKET_LABELS, type Bucket } from "@/api/types";
import { X, Inbox } from "@/components/icons";
import { useUiStore } from "@/store/ui";

// Responsive layout:
// - md+ : persistent rail on the left (always visible)
// - below md : slide-in drawer triggered by the TopBar hamburger
//
// We render both forms and let Tailwind toggle visibility — the drawer's
// state lives in Zustand so the topbar button and any nav link can flip it.

const BUCKET_ACCENT: Record<Bucket, string> = {
  pending: "text-bucket-pending",
  in_progress: "text-bucket-progress",
  review: "text-bucket-review",
  failed: "text-bucket-failed",
  done: "text-bucket-done",
};

function NavList({ onClick }: { onClick?: () => void }) {
  const active = useUiStore((s) => s.activeBucket);
  const setActive = useUiStore((s) => s.setActiveBucket);
  const view = useUiStore((s) => s.view);
  const setView = useUiStore((s) => s.setView);

  return (
    <nav className="space-y-1" aria-label="Queue panels">
      {BUCKETS.map((bucket) => {
        // The Review bucket is "active" only when the review view is mounted;
        // the other buckets are active when selected AND the dashboard view
        // is mounted. This keeps the rail honest about what the user sees.
        const isReview = bucket === "review";
        const isActive = isReview
          ? view === "review"
          : bucket === active && view === "dashboard";
        return (
          <button
            key={bucket}
            type="button"
            onClick={() => {
              setActive(bucket);
              setView(isReview ? "review" : "dashboard");
              onClick?.();
            }}
            className={
              "flex w-full items-center gap-3 rounded-md px-3 py-2 text-left text-sm font-medium transition " +
              (isActive
                ? "bg-accent/10 text-accent dark:bg-accent/20"
                : "text-neutral-700 hover:bg-neutral-100 dark:text-neutral-300 dark:hover:bg-neutral-800")
            }
          >
            <Inbox className={"h-4 w-4 " + BUCKET_ACCENT[bucket]} />
            <span>{BUCKET_LABELS[bucket]}</span>
          </button>
        );
      })}
    </nav>
  );
}

export function Sidebar() {
  const open = useUiStore((s) => s.sidebarOpen);
  const setOpen = useUiStore((s) => s.setSidebarOpen);

  return (
    <>
      {/* Persistent rail, md+ */}
      <aside className="hidden md:flex md:w-60 md:shrink-0 md:flex-col md:border-r md:border-neutral-200 md:bg-white md:p-4 md:dark:border-neutral-800 md:dark:bg-neutral-900">
        <p className="mb-3 px-2 text-xs font-semibold uppercase tracking-wider text-neutral-500">
          Library
        </p>
        <NavList />
      </aside>

      {/* Drawer, below md */}
      <AnimatePresence>
        {open && (
          <>
            <motion.div
              key="scrim"
              className="fixed inset-0 z-40 bg-black/40 md:hidden"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.15 }}
              onClick={() => setOpen(false)}
              aria-hidden
            />
            <motion.aside
              key="drawer"
              className="fixed inset-y-0 left-0 z-50 flex w-72 max-w-[85vw] flex-col border-r border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900 md:hidden"
              initial={{ x: "-100%" }}
              animate={{ x: 0 }}
              exit={{ x: "-100%" }}
              transition={{ type: "spring", stiffness: 320, damping: 32 }}
              role="dialog"
              aria-label="Navigation drawer"
            >
              <div className="mb-4 flex items-center justify-between">
                <p className="text-xs font-semibold uppercase tracking-wider text-neutral-500">
                  Library
                </p>
                <button
                  type="button"
                  onClick={() => setOpen(false)}
                  aria-label="Close drawer"
                  className="rounded-md p-1 hover:bg-neutral-100 dark:hover:bg-neutral-800"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>
              <NavList onClick={() => setOpen(false)} />
            </motion.aside>
          </>
        )}
      </AnimatePresence>
    </>
  );
}
