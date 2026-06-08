// Review page — Tinder-style deck. Wraps the existing ReviewDeck component
// (which preserves test invariants: test-ids, button names, keyboard
// shortcuts) but with the new Rekordbox chrome.
import { ReviewDeck } from "@/review/ReviewDeck";
import { Flame } from "@/shared/icons";

export function Review() {
  return (
    <div className="grid-bg min-h-full">
      <div className="mx-auto max-w-3xl space-y-4 p-6">
        <header>
          <div className="flex items-center gap-2">
            <Flame className="h-5 w-5 text-signal-warn" />
            <p className="text-2xs font-mono uppercase tracking-[0.18em] text-signal-warn">
              Decide
            </p>
          </div>
          <h1 className="mt-1 text-xl font-bold tracking-tight text-neutral-100">
            Review queue
          </h1>
          <p className="mt-1 text-2xs text-neutral-500">
            Swipe, click, or use the arrow keys. Hit "Open inspector →" for full
            alternates + metadata.
          </p>
        </header>
        <ReviewDeck />
      </div>
    </div>
  );
}
