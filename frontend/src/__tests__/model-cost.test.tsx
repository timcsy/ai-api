import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { EstimateBasis, ModelCost } from "@/components/model-cost";
import { unitPrice } from "@/lib/estimates";

const DATA = {
  basis: "own", twd_per_usd: 32,
  models: {
    "azure/day": { daily_usd: 0.12, percent_per_day: 2, days_left: 50, enough_for_month: true },
    "azure/big": { daily_usd: 1.5, percent_per_day: 25, days_left: 4, enough_for_month: false },
    "azure/new": { daily_usd: 0.5, percent_per_day: null, days_left: null, enough_for_month: null },
  },
};
const PAGE = { input_per_1k: "0", output_per_1k: "0", price_unit: "page", price_per_unit: "0.01" };

function show(body: unknown, slugs: string[]) {
  vi.spyOn(globalThis, "fetch").mockImplementation(
    async () => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } }),
  );
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <EstimateBasis />
      {slugs.map((s) => (
        <ModelCost key={s} slug={s} price={s === "azure/ocr" ? PAGE : null} />
      ))}
    </QueryClientProvider>,
  );
}

it("shows a day of my own work in TWD, its share and how long it lasts", async () => {
  show(DATA, ["azure/day", "azure/big", "azure/new"]);
  expect(await screen.findByText("每天約 NT$3.8")).toBeInTheDocument();
  expect(screen.getByText(/約 2%，這個月都夠用/)).toBeInTheDocument();
  expect(screen.getByText("每天約 NT$48")).toBeInTheDocument();
  expect(screen.getByText(/約 25%，大約還能用 4 天/)).toBeInTheDocument();
  expect(screen.getByText("每天約 NT$16")).toBeInTheDocument();
  expect(screen.getByText(/照你近 30 天/)).toBeInTheDocument();
});

it("says so when the numbers are not mine, and shows unit prices", async () => {
  show({ ...DATA, basis: "typical" }, ["azure/ocr", "azure/none"]);
  expect(await screen.findByText(/你的使用紀錄還不夠/)).toBeInTheDocument();
  expect(screen.getByText("每頁約 NT$0.3")).toBeInTheDocument();
  expect(screen.getByText("還沒有定價")).toBeInTheDocument();
});

it("unit prices: per thousand characters, per million tokens, USD without a rate", () => {
  expect(unitPrice({ ...PAGE, price_unit: "character", price_per_unit: "0.000015" }, 32)).toBe("每千字元約 NT$0.5");
  expect(unitPrice({ input_per_1k: "0.001", output_per_1k: "0.002" }, 32)).toBe("每百萬 token 輸入約 NT$32、輸出約 NT$64");
  expect(unitPrice(PAGE, null)).toBe("每頁約 US$0.01");
});
