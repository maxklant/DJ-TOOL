// Cover art tile. If a `trackId` is provided, renders the real Spotify
// album image via /api/tracks/{id}/cover-art (cached server-side); falls
// back to a deterministic gradient + artist initials on error or while
// loading. Without trackId, always shows the gradient. The gradient stays
// useful for: artist-only contexts, sidebar nav, log entries, and as the
// fallback when Spotify doesn't have art.
import { useState } from "react";

interface Props {
  artist: string;
  size?: "xs" | "sm" | "md" | "lg" | "xl";
  trackId?: string;
  testId?: string;
  className?: string;
}

const SIZE_CLASS: Record<NonNullable<Props["size"]>, string> = {
  xs: "h-7 w-7 text-2xs rounded",
  sm: "h-10 w-10 text-xs rounded-md",
  md: "h-16 w-16 text-base rounded-lg",
  lg: "h-32 w-32 text-2xl rounded-xl",
  xl: "h-48 w-48 text-4xl rounded-xl",
};

const SIZE_TO_API: Record<NonNullable<Props["size"]>, string> = {
  xs: "sm",
  sm: "sm",
  md: "md",
  lg: "lg",
  xl: "lg",
};

const PALETTES = [
  "from-cyan-500 via-blue-700 to-indigo-900",
  "from-emerald-500 via-teal-700 to-cyan-900",
  "from-fuchsia-500 via-purple-700 to-indigo-900",
  "from-orange-500 via-red-700 to-rose-900",
  "from-yellow-500 via-orange-700 to-red-900",
  "from-lime-500 via-emerald-700 to-teal-900",
  "from-violet-500 via-fuchsia-700 to-pink-900",
  "from-sky-500 via-cyan-700 to-emerald-900",
];

function hashIndex(s: string, mod: number): number {
  let hash = 0;
  for (let i = 0; i < s.length; i++) hash = (hash * 31 + s.charCodeAt(i)) | 0;
  return Math.abs(hash) % mod;
}

function initialsFor(artist: string): string {
  const parts = artist.trim().split(/\s+/);
  if (parts.length === 0 || parts[0] === "") return "??";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

function paletteFor(artist: string): string {
  return PALETTES[hashIndex(artist, PALETTES.length)];
}

export function CoverArt({
  artist,
  size = "sm",
  trackId,
  testId,
  className = "",
}: Props) {
  const [imgFailed, setImgFailed] = useState(false);
  const showImage = trackId && !imgFailed;
  const apiSize = SIZE_TO_API[size];

  const sizeClass = SIZE_CLASS[size];

  if (showImage) {
    return (
      <div
        data-testid={testId}
        className={"relative shrink-0 overflow-hidden " + sizeClass + " " + className}
      >
        {/* fallback gradient sits underneath, visible while image loads or
            if it never loads (no album art / 404 / 502) */}
        <div
          aria-hidden
          className={
            "absolute inset-0 flex items-center justify-center bg-gradient-to-br font-bold text-white " +
            paletteFor(artist)
          }
        >
          {initialsFor(artist)}
        </div>
        <img
          src={`/api/tracks/${trackId}/cover-art?size=${apiSize}`}
          alt={`Cover art for ${artist}`}
          loading="lazy"
          decoding="async"
          onError={() => setImgFailed(true)}
          className="absolute inset-0 h-full w-full object-cover"
        />
      </div>
    );
  }

  return (
    <div
      data-testid={testId}
      className={
        "flex shrink-0 items-center justify-center bg-gradient-to-br font-bold text-white shadow-card " +
        sizeClass +
        " " +
        paletteFor(artist) +
        " " +
        className
      }
    >
      {initialsFor(artist)}
    </div>
  );
}

export { hashIndex, initialsFor, paletteFor };
