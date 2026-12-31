import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { EstimateBasis, ModelCost } from "@/components/model-cost";
import { priceTable } from "@/lib/estimates";

const DATA = {
  basis: "own", twd_per_usd: 32,
  models: {
    "azure/day": { daily_usd: 0.12, percent_per_day: 2, days_left: 50, enough_for_month: true },
    "azure/big": { daily_usd: 1.5, percent_per_day: 25, days_left: 4, enough_for_month: false },
    "azure/new": { daily_usd: 0.5, percent_per_day: null, days_left: null, enough_for_month: null },
  },
};
const TOKENS = { input_per_1k: "0.0025", cached_input_per_1k: "0.00025", output_per_1k: "0.015" };
const PAGE = { input_per_1k: "0", output_per_1k: "0", price_unit: "page", price_per_unit: "0.01" };

const ROLES = { configured: true, install_default: null, models: { "azure/luna": { role: "everyday" } } };

function show(body: unknown, slugs: string[], showPrice = true) {
  vi.spyOn(globalThis, "fetch").mockImplementation(
    async (input) => new Response(JSON.stringify(String(input).includes("model-roles") ? ROLES : body), { status: 200, headers: { "Content-Type": "application/json" } }),
  );
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <EstimateBasis />
      {slugs.map((s) => (
        <ModelCost showPrice={showPrice} key={s} slug={s} price={s === "azure/ocr" ? PAGE : s === "azure/none" ? null : TOKENS} />
      ))}
    </QueryClientProvider>,
  );
}

it("shows how fast my own work uses up the quota, as a percentage", async () => {
  show(DATA, ["azure/day", "azure/big"]);
  expect(await screen.findByText("使用速率：每天約 2%")).toBeInTheDocument();
  expect(screen.getByText(/這個月都夠用/)).toBeInTheDocument();
  expect(screen.getByText("使用速率：每天約 25%")).toBeInTheDocument();
  expect(screen.getByText(/大約還能用 4 天/)).toBeInTheDocument();
  expect(screen.getByText(/照你近 30 天/)).toBeInTheDocument();
});

it("lists the original price in USD and TWD", async () => {
  show(DATA, ["azure/day"]);
  expect(await screen.findByText("US$2.5（NT$80）")).toBeInTheDocument();
  expect(screen.getByText("US$0.25（NT$8）")).toBeInTheDocument();
  expect(screen.getByText("US$15（NT$480）")).toBeInTheDocument();
  expect(screen.getByText("每百萬 token")).toBeInTheDocument();
});

it("keeps the price one tap away, and out of the list", async () => {
  const { unmount } = show(DATA, ["azure/day"]);
  expect((await screen.findByText("查看原價")).closest("details")).not.toHaveAttribute("open");
  unmount();
  show(DATA, ["azure/day"], false);
  expect(await screen.findByText("使用速率：每天約 2%")).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/\$/);
});

it("without a quota yet shows prices and says when the percentage appears", async () => {
  show({ ...DATA, models: { "azure/new": DATA.models["azure/new"] } }, ["azure/new"]);
  expect(await screen.findByText(/額度開始計算後/)).toBeInTheDocument();
  expect(screen.getByText("US$2.5（NT$80）")).toBeInTheDocument();
  expect(screen.queryByText(/使用速率：/)).toBeNull();
});

it("says so when the habits are not mine; other units and no price", async () => {
  show({ ...DATA, basis: "typical" }, ["azure/ocr", "azure/none"]);
  expect(await screen.findByText(/你的使用紀錄還不夠/)).toBeInTheDocument();
  expect(screen.getByText("每頁")).toBeInTheDocument();
  expect(screen.getByText("US$0.01（NT$0.32）")).toBeInTheDocument();
  expect(screen.getByText("還沒有定價")).toBeInTheDocument();
});

it("prices per thousand characters, and USD only without a rate", () => {
  expect(priceTable({ ...PAGE, price_unit: "character", price_per_unit: "0.000015" }, 32)).toEqual({
    per: "每千字元", rows: [{ label: "價格", usd: "US$0.015", twd: "NT$0.48" }],
  });
  expect(priceTable(PAGE, null).rows[0]).toEqual({ label: "價格", usd: "US$0.01", twd: null });
});

it("an everyday model still works after the quota is used up", async () => {
  const gone = { daily_usd: 1, percent_per_day: 5, days_left: 0, enough_for_month: false };
  show({ ...DATA, models: { "azure/luna": gone, "azure/big": gone } }, ["azure/luna", "azure/big"]);
  expect(await screen.findByText(/額度用完仍可使用/)).toBeInTheDocument();
  expect(screen.getByText(/剩下的不到一天份/)).toBeInTheDocument();
});
