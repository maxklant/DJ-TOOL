import { BUCKETS, BUCKET_LABELS, type Bucket } from "@/api/types";
import { QueuePanel } from "@/components/QueuePanel";
import { useUiStore } from "@/store/ui";

// Responsive grid:
// - 2xl: 5 columns, one panel each (target: ultra-wide DJ rig screens).
// - xl: 5 columns with tighter gaps.
// - lg: 5 columns.
// - md: 2-column grid (Pending, In-progress on row 1; Review, Failed on row 2;
//   Done on row 3 spanning both columns).
// - below md: stack — only the active panel is visible (chosen in the sidebar
//   drawer), the rest scroll-collapse into compact summary chips.

export function Dashboard() {
  const active = useUiStore((s) => s.activeBucket);

  return (
    <main className="flex-1 overflow-y-auto p-3 sm:p-4">
      {/* Mobile: stacked summary chips for inactive buckets + full panel for active */}
      <div className="md:hidden">
        <div className="mb-3 grid grid-cols-2 gap-2">
          {BUCKETS.filter((b) => b !== active).map((b) => (
            <SummaryChip key={b} bucket={b} />
          ))}
        </div>
        <div className="min-h-[60vh]">
          <QueuePanel bucket={active} />
        </div>
      </div>

      {/* Tablet + : grid of all five panels */}
      <div className="hidden gap-3 md:grid md:grid-cols-2 md:auto-rows-[minmax(0,1fr)] lg:grid-cols-5 lg:gap-4 xl:gap-5">
        {BUCKETS.map((bucket) => (
          <div key={bucket} className="min-h-[40vh] lg:min-h-[70vh]">
            <QueuePanel bucket={bucket} />
          </div>
        ))}
      </div>
    </main>
  );
}

function SummaryChip({ bucket }: { bucket: Bucket }) {
  const setActive = useUiStore((s) => s.setActiveBucket);
  return (
    <button
      type="button"
      onClick={() => setActive(bucket)}
      className="rounded-md border border-neutral-200 bg-white px-3 py-2 text-left text-xs hover:border-accent dark:border-neutral-800 dark:bg-neutral-900"
    >
      <p className="font-medium">{BUCKET_LABELS[bucket]}</p>
    </button>
  );
}
