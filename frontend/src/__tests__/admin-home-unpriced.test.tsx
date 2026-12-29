import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { AdminHomePage } from "@/routes/admin/home";

vi.mock("@/components/admin-home-charts", () => ({ DashboardCharts: () => null }));

const visibility = { provider_has_credential: true, visible_member_count: 1, total_active_members: 1 };

let budget: unknown = null;

function show(models: unknown[]) {
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = String(input);
    const body = url.includes("catalog/models")
      ? models
      : url.includes("audit")
        ? { rows: [] }
        : url.includes("system/info")
          ? { request_body_limit_mb: 20 }
          : url.includes("/admin/budget")
            ? { overview: budget }
          : [{ id: "x", status: "active" }];
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <AdminHomePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

it("names active models without a price, because their cost counts as zero", async () => {
  show([
    { slug: "azure/priced", status: "active", price: { input_per_1k: "1" }, visibility },
    { slug: "azure/no-price", status: "active", price: null, visibility },
    { slug: "azure/retired", status: "deprecated", price: null, visibility },
  ]);
  expect(await screen.findByText(/1 個模型還沒定價/)).toBeInTheDocument();
  expect(screen.getByText(/azure\/no-price/)).toBeInTheDocument();
  expect(screen.queryByText(/azure\/retired/)).toBeNull();
});

it("says nothing when every active model has a price", async () => {
  show([{ slug: "azure/priced", status: "active", price: { input_per_1k: "1" }, visibility }]);
  expect(await screen.findByRole("heading", { name: "總覽" })).toBeInTheDocument();
  expect(screen.queryByText(/還沒定價/)).toBeNull();
});

it("puts a budget warning before everything else", async () => {
  budget = { state: "tight", exhausted: false };
  show([{ slug: "azure/no-price", status: "active", price: null, visibility }]);
  const warning = await screen.findByText(/接近或超過本月預算/);
  const unpriced = await screen.findByText(/還沒定價/);
  expect(warning.compareDocumentPosition(unpriced) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByRole("link", { name: "去看預算" })).toHaveAttribute("href", "/admin/observability/budget");
  budget = null;
});
