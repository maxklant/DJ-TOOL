import { motion, useMotionValue, useTransform } from "framer-motion";
import { type ReactNode, useEffect } from "react";

import type { ReviewItem } from "@/api/types";
import { CoverArt } from "@/shared/CoverArt";

interface Props {
  item: ReviewItem;
  onApprove: () => void;
  onReject: () => void;
  onArchive: () => void;
  children: ReactNode;
}

const SWIPE_THRESHOLD_X = 140;
const SWIPE_THRESHOLD_Y = -110;

function reasonHint(reason: string): string {
  switch (reason) {
    case "confidence_gap":
      return "Top candidates scored too close to auto-pick.";
    case "not_extended_mix":
      return "No Extended Mix found — confirm this version is acceptable.";
    case "low_confidence":
      return "Best candidate didn't clear the auto-approve threshold.";
    case "ambiguous_metadata":
      return "Multiple candidates disagree on artist/title.";
    case "quality_mismatch":
      return "Best candidate fell below your codec/bitrate floor.";
    default:
      return reason.replace(/_/g, " ");
  }
}

export function SwipeCard({ item, onApprove, onReject, onArchive, children }: Props) {
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const rotate = useTransform(x, [-300, 0, 300], [-12, 0, 12]);
  const approveOpacity = useTransform(x, [40, 120], [0, 1]);
  const rejectOpacity = useTransform(x, [-120, -40], [1, 0]);
  const archiveOpacity = useTransform(y, [-120, -40], [1, 0]);

  // Reset position when the card swaps (item changed).
  useEffect(() => {
    x.set(0);
    y.set(0);
  }, [item.review_id, x, y]);

  return (
    <motion.div
      drag
      dragSnapToOrigin
      dragElastic={0.6}
      style={{ x, y, rotate }}
      onDragEnd={(_event, info) => {
        if (info.offset.x > SWIPE_THRESHOLD_X) onApprove();
        else if (info.offset.x < -SWIPE_THRESHOLD_X) onReject();
        else if (info.offset.y < SWIPE_THRESHOLD_Y) onArchive();
      }}
      className="relative mx-auto flex max-w-2xl flex-col gap-4 rounded-3xl border border-surface-border bg-surface-raised p-6 shadow-tile"
      data-testid="swipe-card"
    >
      <motion.div
        style={{ opacity: approveOpacity }}
        className="pointer-events-none absolute right-5 top-5 rounded-md border-2 border-accent px-2.5 py-1 text-xs font-bold uppercase tracking-wider text-accent"
      >
        Approve
      </motion.div>
      <motion.div
        style={{ opacity: rejectOpacity }}
        className="pointer-events-none absolute left-5 top-5 rounded-md border-2 border-rose-500 px-2.5 py-1 text-xs font-bold uppercase tracking-wider text-rose-500"
      >
        Reject
      </motion.div>
      <motion.div
        style={{ opacity: archiveOpacity }}
        className="pointer-events-none absolute left-1/2 top-5 -translate-x-1/2 rounded-md border-2 border-sky-400 px-2.5 py-1 text-xs font-bold uppercase tracking-wider text-sky-400"
      >
        Archive
      </motion.div>

      <div className="flex items-start gap-5">
        <CoverArt
          artist={item.artist}
          size="md"
          trackId={item.track_id}
          testId="cover-placeholder"
        />
        <div className="flex-1 min-w-0">
          <p className="truncate text-xs font-medium uppercase tracking-wider text-neutral-400">
            {item.artist}
          </p>
          <p className="truncate text-2xl font-semibold text-neutral-50">
            {item.title}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
            <span className="rounded-full bg-accent/15 px-2 py-0.5 font-medium text-accent">
              {item.mix_type}
            </span>
            <ScorePill value={item.score} />
            {item.reason === "not_extended_mix" ? (
              <span className="rounded-full bg-amber-500/20 px-2 py-0.5 font-semibold text-amber-300">
                ⚠ {reasonHint(item.reason)}
              </span>
            ) : (
              <span className="text-neutral-400">{reasonHint(item.reason)}</span>
            )}
          </div>
        </div>
      </div>

      <div className="rounded-xl bg-surface-inset px-4 py-3 text-xs">
        <p className="truncate font-mono text-[11px] text-neutral-300">
          {item.candidate.filename}
        </p>
        <p className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-neutral-400">
          <span className="font-medium text-neutral-300">{item.candidate.uploader}</span>
          <span data-testid="codec" className="uppercase">
            {item.candidate.codec ?? "?"}
          </span>
          <span>{item.candidate.bitrate ?? "?"} kbps</span>
          <span className="ml-auto text-neutral-500">
            conf {Math.round((item.candidate.confidence ?? 0) * 100)}%
          </span>
        </p>
      </div>

      <div className="rounded-xl bg-surface-inset p-3">{children}</div>

      <div className="flex items-center justify-between gap-2 pt-2">
        <button
          type="button"
          onClick={onReject}
          className="flex-1 rounded-xl border border-rose-500/40 px-4 py-2.5 text-sm font-semibold text-rose-300 transition hover:bg-rose-500/10"
        >
          ← Reject
        </button>
        <button
          type="button"
          onClick={onArchive}
          className="flex-1 rounded-xl border border-sky-500/40 px-4 py-2.5 text-sm font-semibold text-sky-300 transition hover:bg-sky-500/10"
        >
          ↑ Archive
        </button>
        <button
          type="button"
          onClick={onApprove}
          className="flex-1 rounded-xl bg-accent px-4 py-2.5 text-sm font-bold text-black transition hover:bg-accent-soft"
        >
          Approve →
        </button>
      </div>
    </motion.div>
  );
}

function ScorePill({ value }: { value: number }) {
  const tone =
    value >= 85
      ? "bg-accent/15 text-accent"
      : value >= 70
        ? "bg-amber-500/15 text-amber-300"
        : "bg-rose-500/15 text-rose-300";
  return (
    <span
      className={
        "rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold uppercase tracking-wider " +
        tone
      }
    >
      {value}
    </span>
  );
}
