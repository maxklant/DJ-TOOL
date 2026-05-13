import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { SpectrogramPanel } from "@/review/SpectrogramPanel";

describe("SpectrogramPanel", () => {
  it("hides the image until toggled on", () => {
    render(<SpectrogramPanel trackId="t-1" />);
    expect(screen.queryByRole("img", { name: /spectrogram/i })).toBeNull();
    expect(screen.getByRole("button", { name: /show spectrogram/i })).toBeInTheDocument();
  });

  it("renders the image and an 'hide' button after toggle", async () => {
    const user = userEvent.setup();
    render(<SpectrogramPanel trackId="t-1" />);
    await user.click(screen.getByRole("button", { name: /show spectrogram/i }));
    const img = screen.getByRole("img", { name: /spectrogram/i }) as HTMLImageElement;
    expect(img.src).toContain("/api/tracks/t-1/spectrogram");
    expect(screen.getByRole("button", { name: /hide spectrogram/i })).toBeInTheDocument();
  });
});
