import { describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";

import { ReviewPage } from "@/review/ReviewPage";

vi.mock("@/review/ReviewDeck", () => ({
  ReviewDeck: () => <div data-testid="deck-mock" />,
}));

function wrap(node: React.ReactElement) {
  const qc = new QueryClient();
  return <QueryClientProvider client={qc}>{node}</QueryClientProvider>;
}

describe("ReviewPage", () => {
  it("renders the deck inside a page chrome with a title", () => {
    render(wrap(<ReviewPage />));
    expect(screen.getByText(/review queue/i)).toBeInTheDocument();
    expect(screen.getByTestId("deck-mock")).toBeInTheDocument();
  });
});
