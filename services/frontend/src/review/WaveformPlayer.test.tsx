import { describe, expect, it, vi } from "vitest";
import { render, waitFor } from "@testing-library/react";

import { WaveformPlayer } from "@/review/WaveformPlayer";

const mockInstance = {
  play: vi.fn(),
  pause: vi.fn(),
  destroy: vi.fn(),
  isPlaying: vi.fn().mockReturnValue(false),
  load: vi.fn().mockResolvedValue(undefined),
};
const ctorMock = vi.fn(() => mockInstance);

vi.mock("wavesurfer.js", () => ({
  default: { create: (...args: unknown[]) => ctorMock(...args) },
}));

global.fetch = vi.fn().mockResolvedValue({
  ok: true,
  json: async () => ({ peaks: [0.1, 0.2, 0.3], sample_rate: 22050 }),
}) as never;

describe("WaveformPlayer", () => {
  it("instantiates wavesurfer and autoplays on mount", async () => {
    render(<WaveformPlayer trackId="t-1" autoplay />);
    await waitFor(() => expect(ctorMock).toHaveBeenCalled());
    await waitFor(() => expect(mockInstance.play).toHaveBeenCalled());
  });

  it("destroys the wavesurfer instance on unmount", async () => {
    const { unmount } = render(<WaveformPlayer trackId="t-1" autoplay={false} />);
    await waitFor(() => expect(ctorMock).toHaveBeenCalled());
    unmount();
    expect(mockInstance.destroy).toHaveBeenCalled();
  });
});
