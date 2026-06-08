import { ReviewDeck } from "@/review/ReviewDeck";

export function ReviewPage() {
  return (
    <main className="flex-1 overflow-y-auto bg-surface-base p-4 sm:p-8">
      <header className="mb-6">
        <p className="text-xs font-semibold uppercase tracking-[0.18em] text-accent">
          Decide
        </p>
        <h1 className="mt-1 text-3xl font-bold tracking-tight text-neutral-50">
          Review queue
        </h1>
        <p className="mt-1 text-sm text-neutral-400">
          Swipe, click, or use the arrow keys. Hit a card title for full
          alternates and metadata.
        </p>
      </header>
      <ReviewDeck />
    </main>
  );
}
