import { describe, expect, it, vi } from "vitest";
import { render, waitFor } from "@testing-library/react";

import { WaveformPlayer } from "@/review/WaveformPlayer";

// vi.mock factories are hoisted above all top-level code. To share state
// between the factory and the test body we have to use vi.hoisted, which
// runs early enough that the mock can grab the same references the tests
// later assert against.
const { mockInstance, ctorMock } = vi.hoisted(() => {
  const mockInstance = {
    play: vi.fn(),
    pause: vi.fn(),
    playPause: vi.fn(),
    destroy: vi.fn(),
    isPlaying: vi.fn().mockReturnValue(false),
    load: vi.fn().mockResolvedValue(undefined),
    on: vi.fn(),  // event registration: play/pause/finish callbacks
  };
  const ctorMock = vi.fn(() => mockInstance);
  return { mockInstance, ctorMock };
});

vi.mock("wavesurfer.js", () => ({
  default: { create: ctorMock },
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
