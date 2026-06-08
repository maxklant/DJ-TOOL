// Camelot key + BPM display — the signature DJ data point. Monospaced,
// sized for at-a-glance reading in dense tables.
interface Props {
  bpm?: number | null;
  camelotKey?: string | null;
  size?: "sm" | "md";
}

function isMinorKey(k: string): boolean {
  return /A$/i.test(k);
}

export function KeyBpmBadge({ bpm, camelotKey, size = "sm" }: Props) {
  const padding = size === "sm" ? "px-1.5 py-0.5 text-2xs" : "px-2 py-1 text-xs";
  const keyTone = camelotKey
    ? isMinorKey(camelotKey)
      ? "text-key-a"
      : "text-key-b"
    : "text-neutral-500";

  return (
    <span className={"inline-flex items-center gap-1 font-mono " + padding}>
      {bpm != null ? (
        <span className="font-semibold text-neutral-200">{Math.round(bpm)}</span>
      ) : (
        <span className="text-neutral-600">—</span>
      )}
      <span className="text-neutral-700">·</span>
      {camelotKey ? (
        <span className={"font-semibold " + keyTone}>{camelotKey}</span>
      ) : (
        <span className="text-neutral-600">—</span>
      )}
    </span>
  );
}
