import { motion, useMotionValue, useTransform } from "framer-motion";
import { type ReactNode, useEffect } from "react";

import type { ReviewItem } from "@/api/types";

interface Props {
  item: ReviewItem;
  onApprove: () => void;
  onReject: () => void;
  onArchive: () => void;
  children: ReactNode;
}

const SWIPE_THRESHOLD_X = 140;
const SWIPE_THRESHOLD_Y = -110;

function initialsFor(artist: string): string {
  const parts = artist.trim().split(/\s+/);
  if (parts.length === 0 || parts[0] === "") return "??";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

function paletteFor(artist: string): string {
  let hash = 0;
  for (let i = 0; i < artist.length; i++) hash = (hash * 31 + artist.charCodeAt(i)) | 0;
  const palettes = [
    "from-indigo-500 to-fuchsia-500",
    "from-emerald-500 to-cyan-500",
    "from-rose-500 to-amber-500",
    "from-violet-500 to-sky-500",
    "from-orange-500 to-red-500",
  ];
  return palettes[Math.abs(hash) % palettes.length];
}

export function SwipeCard({ item, onApprove, onReject, onArchive, children }: Props) {
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const rotate = useTransform(x, [-300, 0, 300], [-15, 0, 15]);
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
      className="relative mx-auto flex max-w-2xl flex-col gap-3 rounded-2xl border border-neutral-200 bg-white p-5 shadow-2xl dark:border-neutral-800 dark:bg-neutral-900"
      data-testid="swipe-card"
    >
      <motion.div
        style={{ opacity: approveOpacity }}
        className="pointer-events-none absolute right-4 top-4 rounded-md border-2 border-emerald-500 px-2 py-1 text-xs font-bold uppercase tracking-wider text-emerald-500"
      >
        Approve
      </motion.div>
      <motion.div
        style={{ opacity: rejectOpacity }}
        className="pointer-events-none absolute left-4 top-4 rounded-md border-2 border-rose-500 px-2 py-1 text-xs font-bold uppercase tracking-wider text-rose-500"
      >
        Reject
      </motion.div>
      <motion.div
        style={{ opacity: archiveOpacity }}
        className="pointer-events-none absolute left-1/2 top-4 -translate-x-1/2 rounded-md border-2 border-sky-500 px-2 py-1 text-xs font-bold uppercase tracking-wider text-sky-500"
      >
        Archive
      </motion.div>

      <div className="flex items-start gap-4">
        <div
          data-testid="cover-placeholder"
          className={
            "flex h-20 w-20 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br text-2xl font-bold text-white shadow " +
            paletteFor(item.artist)
          }
        >
          {initialsFor(item.artist)}
        </div>
        <div className="flex-1">
          <p className="text-sm font-medium text-neutral-500 dark:text-neutral-400">{item.artist}</p>
          <p className="text-2xl font-semibold text-neutral-900 dark:text-neutral-50">{item.title}</p>
          <div className="mt-2 flex items-center gap-3 text-xs">
            <span className="rounded-full bg-accent/10 px-2 py-1 font-medium text-accent">{item.mix_type}</span>
            <span className="font-mono uppercase text-neutral-500">{item.score}</span>
            <span className="text-neutral-400">{item.reason.replace(/_/g, " ")}</span>
          </div>
        </div>
      </div>

      <div className="rounded-lg bg-neutral-50 p-3 text-xs text-neutral-600 dark:bg-neutral-800 dark:text-neutral-300">
        <p className="font-mono text-[11px] leading-relaxed">{item.candidate.filename}</p>
        <p className="mt-1 text-neutral-500">
          <span className="font-medium">{item.candidate.uploader}</span>
          {" · "}
          <span data-testid="codec" className="uppercase">{item.candidate.codec ?? "?"}</span>
          {" · "}
          <span>{item.candidate.bitrate ?? "?"} kbps</span>
        </p>
      </div>

      <div className="rounded-lg bg-neutral-100 p-3 dark:bg-neutral-800">{children}</div>

      <div className="flex items-center justify-between gap-2 pt-2">
        <button
          type="button"
          onClick={onReject}
          className="flex-1 rounded-lg border border-rose-300 px-4 py-2 text-sm font-medium text-rose-700 hover:bg-rose-50 dark:border-rose-700 dark:text-rose-300 dark:hover:bg-rose-950"
        >
          ← Reject
        </button>
        <button
          type="button"
          onClick={onArchive}
          className="flex-1 rounded-lg border border-sky-300 px-4 py-2 text-sm font-medium text-sky-700 hover:bg-sky-50 dark:border-sky-700 dark:text-sky-300 dark:hover:bg-sky-950"
        >
          ↑ Archive
        </button>
        <button
          type="button"
          onClick={onApprove}
          className="flex-1 rounded-lg border border-emerald-300 px-4 py-2 text-sm font-medium text-emerald-700 hover:bg-emerald-50 dark:border-emerald-700 dark:text-emerald-300 dark:hover:bg-emerald-950"
        >
          Approve →
        </button>
      </div>
    </motion.div>
  );
}
