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
  twd_per_usd: 32,
  quota: { status: "counting", percent: 38, enforced: false, resets_on: "2027-01-01", starts_on: null, topup: null },
  has_unpriced: false,
  models: [
    { model: "azure/big", display_name: "Big", cost_usd: 5, percent: 82, call_count: 40 },
    { model: "azure/tiny", display_name: null, cost_usd: 0.004, percent: 0, call_count: 1 },
  ],
};

describe("<SpendingCard />", () => {
  it("leads with the percentage; costs per model come second, in TWD", async () => {
    renderCard(BODY);
    expect(await screen.findByText("38%")).toBeInTheDocument();
    expect(screen.getByText("Big")).toBeInTheDocument();
    expect(screen.getByText("NT$160")).toBeInTheDocument();
    expect(screen.getByText("azure/tiny")).toBeInTheDocument();
    expect(screen.getByText("NT$0.1")).toBeInTheDocument();
    expect(screen.getByText(/本月共 NT\$196，今天 NT\$13/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/全校/);
    expect(screen.queryByText(/還沒定價/)).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("handles no usage, no exchange rate and unpriced calls", async () => {
    const { unmount } = renderCard({ ...BODY, today_usd: 0, month_usd: 0, models: [], quota: { ...BODY.quota, percent: 0 } });
    expect(await screen.findByText("0%")).toBeInTheDocument();
    expect(screen.queryByText("用在哪些模型")).not.toBeInTheDocument();
    unmount();
    renderCard({ ...BODY, twd_per_usd: null, has_unpriced: true });
    expect(await screen.findByText("US$5.00")).toBeInTheDocument();
    expect(screen.getByText(/還沒定價/)).toBeInTheDocument();
  });

  it("says when calls are slowed down, and that nobody has to unlock it", async () => {
    renderCard({ ...BODY, slowed: true, alert: { reasons: ["fast"], suggested_model: null } });
    expect(await screen.findByText(/每次呼叫會多等幾秒.*自動恢復/)).toBeInTheDocument();
    expect(screen.getByText(/今天有一段時間用得很快/)).toBeInTheDocument();
    expect(screen.queryByText(/今天花得比平常多/)).not.toBeInTheDocument();
    expect(screen.getByText(/撤回可疑的金鑰/)).toBeInTheDocument();
  });

  it("explains an unusual day and what to do next", async () => {
    renderCard({
      ...BODY,
      alert: {
        reasons: ["expensive_model", "long_context", "burst"],
        suggested_model: { slug: "azure/day", display_name: "Day" },
      },
    });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/今天花得比平常多/);
    expect(alert).toHaveTextContent(/主力模型 Day.*少很多/);
    expect(alert).toHaveTextContent(/重要.*能力較強的模型/);
    expect(alert).toHaveTextContent(/開新對話/);
    expect(alert).toHaveTextContent(/金鑰/);
    expect(alert).not.toHaveTextContent(/一樣好/);
  });

  it("renders nothing when the request fails", async () => {
    const { container } = renderCard({ error: {} }, 500);
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
