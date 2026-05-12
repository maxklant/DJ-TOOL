import { useEffect } from "react";

import { useShortcutStore, type Shortcut } from "@/store/shortcuts";

// Single global listener that dispatches to the Zustand registry. Components
// register/unregister via `useShortcut(...)`. Press-and-hold doesn't repeat
// because we filter on `event.repeat`.

function normalizeKey(event: KeyboardEvent): string {
  // Normalize a few aliases. The store registers `?` as the help shortcut
  // — browsers report it on shift+/ on US layouts.
  if (event.key === "?" || (event.key === "/" && event.shiftKey)) return "?";
  return event.key;
}

function isTypingInField(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    target.isContentEditable
  );
}

export function useGlobalShortcuts(): void {
  const registry = useShortcutStore((s) => s.registry);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.repeat) return;
      if (isTypingInField(event.target)) return;
      const key = normalizeKey(event);
      const match = registry.get(key);
      if (!match) return;
      event.preventDefault();
      match.handler();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [registry]);
}

export function useShortcut(sc: Shortcut): void {
  const register = useShortcutStore((s) => s.register);
  useEffect(() => register(sc), [register, sc.key, sc.label, sc.handler, sc.scope]);
}
