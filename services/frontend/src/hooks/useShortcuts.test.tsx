import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useShortcutStore } from "@/store/shortcuts";
import { useGlobalShortcuts, useShortcut } from "@/hooks/useShortcuts";

function Harness({
  bindings,
}: {
  bindings: { key: string; label: string; handler: () => void }[];
}) {
  useGlobalShortcuts();
  for (const sc of bindings) {
    // eslint-disable-next-line react-hooks/rules-of-hooks
    useShortcut(sc);
  }
  return null;
}

describe("useShortcuts", () => {
  beforeEach(() => {
    // reset registry between tests
    useShortcutStore.setState({ registry: new Map(), helpOpen: false });
  });

  afterEach(() => {
    useShortcutStore.setState({ registry: new Map(), helpOpen: false });
  });

  it("dispatches '?' to the registered help shortcut", async () => {
    const handler = vi.fn();
    render(<Harness bindings={[{ key: "?", label: "Show help", handler }]} />);

    await userEvent.keyboard("?");
    expect(handler).toHaveBeenCalledOnce();
  });

  it("dispatches single-letter shortcuts", async () => {
    const handler = vi.fn();
    render(<Harness bindings={[{ key: "t", label: "Toggle theme", handler }]} />);

    await userEvent.keyboard("t");
    expect(handler).toHaveBeenCalledOnce();
  });

  it("does not fire when typing into an input", async () => {
    const handler = vi.fn();
    const { container } = render(
      <div>
        <Harness bindings={[{ key: "t", label: "Toggle theme", handler }]} />
        <input data-testid="field" />
      </div>,
    );

    const input = container.querySelector("input")!;
    input.focus();
    await userEvent.keyboard("t");

    expect(handler).not.toHaveBeenCalled();
  });

  it("unregisters when the component unmounts", async () => {
    const handler = vi.fn();
    const { unmount } = render(
      <Harness bindings={[{ key: "t", label: "Toggle theme", handler }]} />,
    );

    unmount();
    await userEvent.keyboard("t");

    expect(handler).not.toHaveBeenCalled();
  });
});
