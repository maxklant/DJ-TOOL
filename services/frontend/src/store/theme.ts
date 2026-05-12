import { create } from "zustand";

// Persisted in localStorage so a refresh keeps the user's choice. The "system"
// option follows prefers-color-scheme and re-applies on changes.

type Mode = "light" | "dark" | "system";
const STORAGE_KEY = "dj-tool:theme";

function readPersisted(): Mode {
  if (typeof window === "undefined") return "system";
  const raw = window.localStorage.getItem(STORAGE_KEY);
  if (raw === "light" || raw === "dark" || raw === "system") return raw;
  return "system";
}

function prefersDark(): boolean {
  if (typeof window === "undefined" || !window.matchMedia) return false;
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

function applyClass(mode: Mode) {
  if (typeof document === "undefined") return;
  const resolved = mode === "system" ? (prefersDark() ? "dark" : "light") : mode;
  document.documentElement.classList.toggle("dark", resolved === "dark");
}

interface ThemeState {
  mode: Mode;
  setMode: (next: Mode) => void;
  toggle: () => void;
  apply: () => void;
}

export const useThemeStore = create<ThemeState>((set, get) => ({
  mode: readPersisted(),
  setMode: (next) => {
    if (typeof window !== "undefined") {
      window.localStorage.setItem(STORAGE_KEY, next);
    }
    applyClass(next);
    set({ mode: next });
  },
  toggle: () => {
    const current = get().mode;
    const next: Mode = current === "dark" ? "light" : "dark";
    get().setMode(next);
  },
  apply: () => applyClass(get().mode),
}));

// React to system-theme changes when the user hasn't pinned a mode.
if (typeof window !== "undefined" && window.matchMedia) {
  const mq = window.matchMedia("(prefers-color-scheme: dark)");
  const handler = () => {
    if (useThemeStore.getState().mode === "system") {
      useThemeStore.getState().apply();
    }
  };
  mq.addEventListener?.("change", handler);
}
