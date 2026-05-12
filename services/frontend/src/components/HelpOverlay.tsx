import { AnimatePresence, motion } from "framer-motion";

import { X } from "@/components/icons";
import { useShortcutStore } from "@/store/shortcuts";

// Press `?` anywhere to open. Lists every registered shortcut from the
// Zustand registry, so adding a new useShortcut(...) in a child component
// auto-populates this overlay.

export function HelpOverlay() {
  const open = useShortcutStore((s) => s.helpOpen);
  const setOpen = useShortcutStore((s) => s.setHelpOpen);
  const registry = useShortcutStore((s) => s.registry);

  const entries = Array.from(registry.values()).sort((a, b) =>
    a.key.localeCompare(b.key),
  );

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          key="overlay"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.12 }}
          role="dialog"
          aria-label="Keyboard shortcuts"
          onClick={(e) => {
            if (e.target === e.currentTarget) setOpen(false);
          }}
        >
          <motion.section
            className="w-full max-w-md rounded-lg bg-white p-6 shadow-xl dark:bg-neutral-900"
            initial={{ scale: 0.96, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.96, opacity: 0 }}
            transition={{ duration: 0.12 }}
          >
            <header className="mb-4 flex items-center justify-between">
              <h2 className="text-sm font-semibold tracking-tight">Keyboard shortcuts</h2>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="rounded-md p-1 hover:bg-neutral-100 dark:hover:bg-neutral-800"
                aria-label="Close"
              >
                <X className="h-5 w-5" />
              </button>
            </header>

            {entries.length === 0 ? (
              <p className="py-6 text-center text-xs text-neutral-500">No shortcuts registered.</p>
            ) : (
              <ul className="space-y-2">
                {entries.map((sc) => (
                  <li key={sc.key} className="flex items-center justify-between text-sm">
                    <span>{sc.label}</span>
                    <kbd className="rounded border border-neutral-300 bg-neutral-100 px-2 py-0.5 font-mono text-xs dark:border-neutral-700 dark:bg-neutral-800">
                      {sc.key}
                    </kbd>
                  </li>
                ))}
              </ul>
            )}
          </motion.section>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
