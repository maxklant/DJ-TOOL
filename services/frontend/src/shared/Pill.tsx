// Status / metadata pill — uniform sizing, color-coded variants. The
// foundational primitive used across every page where a track or worker
// has a discrete state to display.
import type { ReactNode } from "react";

type Tone = "go" | "warn" | "stop" | "info" | "dim" | "accent";

const TONE_CLASSES: Record<Tone, string> = {
  go: "bg-signal-go/15 text-signal-go border-signal-go/30",
  warn: "bg-signal-warn/15 text-signal-warn border-signal-warn/30",
  stop: "bg-signal-stop/15 text-signal-stop border-signal-stop/30",
  info: "bg-signal-info/15 text-signal-info border-signal-info/30",
  dim: "bg-signal-dim/15 text-signal-dim border-signal-dim/30",
  accent: "bg-accent/15 text-accent border-accent/30",
};

interface Props {
  tone?: Tone;
  children: ReactNode;
  className?: string;
  mono?: boolean;
}

export function Pill({ tone = "dim", children, className = "", mono = false }: Props) {
  const base = mono ? "font-mono" : "font-semibold";
  return (
    <span
      className={
        "inline-flex items-center rounded-md border px-1.5 py-0.5 text-2xs uppercase tracking-wider " +
        base +
        " " +
        TONE_CLASSES[tone] +
        " " +
        className
      }
    >
      {children}
    </span>
  );
}

export function StatusDot({ tone = "dim", pulse = false }: { tone?: Tone; pulse?: boolean }) {
  const colorMap: Record<Tone, string> = {
    go: "bg-signal-go",
    warn: "bg-signal-warn",
    stop: "bg-signal-stop",
    info: "bg-signal-info",
    dim: "bg-signal-dim",
    accent: "bg-accent",
  };
  return (
    <span
      className={
        "inline-block h-2 w-2 rounded-full " +
        colorMap[tone] +
        (pulse ? " animate-pulse-slow" : "")
      }
    />
  );
}
