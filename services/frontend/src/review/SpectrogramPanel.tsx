import { useState } from "react";

import { api } from "@/api/client";

interface Props {
  trackId: string;
}

export function SpectrogramPanel({ trackId }: Props) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-lg border border-neutral-200 p-3 dark:border-neutral-800">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="text-xs font-medium uppercase tracking-wider text-neutral-500 hover:text-accent"
      >
        {open ? "Hide spectrogram" : "Show spectrogram"}
      </button>
      {open && (
        <div className="mt-2 overflow-hidden rounded-md bg-black">
          <img
            src={api.spectrogramUrl(trackId)}
            alt={`Spectrogram for track ${trackId}`}
            className="block w-full"
            loading="lazy"
          />
        </div>
      )}
    </div>
  );
}
