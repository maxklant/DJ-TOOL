import { create } from "zustand";

interface ReviewDeckState {
  index: number;
  reset: () => void;
  advance: () => void;
  retreat: () => void;
  setIndex: (i: number) => void;
}

export const useReviewDeckStore = create<ReviewDeckState>((set, get) => ({
  index: 0,
  reset: () => set({ index: 0 }),
  advance: () => set({ index: get().index + 1 }),
  retreat: () => set({ index: Math.max(0, get().index - 1) }),
  setIndex: (i) => set({ index: Math.max(0, i) }),
}));
