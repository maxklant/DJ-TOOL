import { create } from "zustand";

// Per MASTER_SPEC the Tinder review UI in Chain 11 needs mandatory keyboard
// shortcuts (← → ↑). Chain 10's job is the framework: a Zustand registry of
// `key → handler` pairs that any component can extend without touching a
// central switch. The shortcut hook (hooks/useShortcuts.ts) reads this.

export interface Shortcut {
  key: string;
  label: string;
  handler: () => void;
  // Optional scope so we can later silence chain-10 shortcuts when the
  // chain-11 review card has focus.
  scope?: string;
}

interface ShortcutState {
  registry: Map<string, Shortcut>;
  helpOpen: boolean;
  register: (sc: Shortcut) => () => void;
  toggleHelp: () => void;
  setHelpOpen: (open: boolean) => void;
}

export const useShortcutStore = create<ShortcutState>((set, get) => ({
  registry: new Map(),
  helpOpen: false,
  register: (sc) => {
    const next = new Map(get().registry);
    next.set(sc.key, sc);
    set({ registry: next });
    return () => {
      const after = new Map(get().registry);
      after.delete(sc.key);
      set({ registry: after });
    };
  },
  toggleHelp: () => set({ helpOpen: !get().helpOpen }),
  setHelpOpen: (open) => set({ helpOpen: open }),
}));
