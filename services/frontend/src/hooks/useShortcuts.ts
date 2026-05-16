import { useEffect, useRef } from "react";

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
  // Keep handler current without re-registering: inline arrow handlers get a
  // fresh identity every render, and re-registering would trigger a registry
  // update → re-render → re-register loop.
  const handlerRef = useRef(sc.handler);
  handlerRef.current = sc.handler;
  useEffect(
    () =>
      register({
        key: sc.key,
        label: sc.label,
        scope: sc.scope,
        handler: () => handlerRef.current(),
      }),
    [register, sc.key, sc.label, sc.scope],
  );
}
