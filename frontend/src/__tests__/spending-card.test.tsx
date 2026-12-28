import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { SpendingCard } from "@/components/spending-card";

function renderCard(body: unknown, status = 200) {
  vi.spyOn(globalThis, "fetch").mockImplementation(
    async () =>
      new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <SpendingCard />
    </QueryClientProvider>,
  );
}

const BODY = {
  today_usd: 0.421,
  month_usd: 6.13,
  month_start: "2026-12-01T00:00:00+08:00",
  share_percent: 12,
  has_unpriced: false,
  models: [
    { model: "azure/big", display_name: "Big", cost_usd: 5, percent: 82, call_count: 40 },
    { model: "azure/tiny", display_name: null, cost_usd: 0.004, percent: 0, call_count: 1 },
  ],
};

describe("<SpendingCard />", () => {
  it("shows today, this month, share and models", async () => {
    renderCard(BODY);
    expect(await screen.findByText("$0.42")).toBeInTheDocument();
    expect(screen.getByText("$6.13")).toBeInTheDocument();
    expect(screen.getByText("約占全校 12%")).toBeInTheDocument();
    expect(screen.getByText("Big")).toBeInTheDocument();
    expect(screen.getByText("azure/tiny")).toBeInTheDocument();
    expect(screen.getByText("不到 $0.01")).toBeInTheDocument();
    expect(screen.queryByText(/花費為低估/)).not.toBeInTheDocument();
  });

  it("handles no usage, tiny share and unpriced calls", async () => {
    const { unmount } = renderCard({ ...BODY, today_usd: 0, month_usd: 0, share_percent: null, models: [] });
    expect(await screen.findByText("這個月還沒有花費。")).toBeInTheDocument();
    expect(screen.queryByText(/占全校/)).not.toBeInTheDocument();
    unmount();
    renderCard({ ...BODY, share_percent: 0, has_unpriced: true });
    expect(await screen.findByText("占全校不到 1%")).toBeInTheDocument();
    expect(screen.getByText(/花費為低估/)).toBeInTheDocument();
  });

  it("renders nothing when the request fails", async () => {
    const { container } = renderCard({ error: {} }, 500);
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
