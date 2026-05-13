import { ReviewDeck } from "@/review/ReviewDeck";

export function ReviewPage() {
  return (
    <main className="flex-1 overflow-y-auto p-4 sm:p-6">
      <header className="mb-4">
        <h1 className="text-xl font-semibold text-neutral-900 dark:text-neutral-50">
          Review queue
        </h1>
        <p className="text-sm text-neutral-500">
          Decide on tracks the scoring worker couldn't auto-approve. Use the arrow keys.
        </p>
      </header>
      <ReviewDeck />
    </main>
  );
}
