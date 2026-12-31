import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";

import { AdminBudgetPage } from "@/routes/admin/budget";

const SUGGESTED = {
  total_amount: null, currency: "TWD", twd_per_usd: 32, start_date: "2026-01-01", end_date: "2026-12-31",
  month_weights: [100, 60, 100, 100, 100, 100, 50, 50, 100, 100, 100, 100],
  reserve_percent: 10, borrow_percent: 20, member_daily_alert_usd: null, member_alerts_enabled: true,
  enforce: false, advanced_allowance_usd: null, topup_max_usd: null, topup_max_count: 2, topup_pool_percent: 15, member_daily_cap_usd: null, fallback_quota_usd: null,
};
const OVERVIEW = {
  phase: "active", state: "tight", total_usd: 1200, spent_usd: 300, reserve_usd: 120, month_allotment_usd: 100,
  month_spent_usd: 62, month_forecast_usd: 118, borrow_limit_usd: 20, everyday_reserve_usd: 9, would_affect: 2,
  runs_out_on: "2026-10", enough_data: true, everyday_configured: true, unpriced_calls: 0, alert_threshold_usd: 3.5,
  quota_usd: 12, planned_quota_usd: 8, exhausted: false, in_force: { topup_max_usd: 12, member_daily_cap_usd: 35 },
};
let sent: { url: string; method: string; body: Record<string, unknown> }[];
let current: unknown;

beforeEach(() => {
  sent = [];
  current = { config: null, suggested: SUGGESTED, overview: null, days: [], topups: [], fallback_quota_usd: 30, unpriced_models: [] };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    let body: unknown = current;
    if (method !== "GET") {
      sent.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : {} });
      body = url.endsWith("/preview")
        ? OVERVIEW
        : { config: { ...SUGGESTED, total_amount: 38400 }, suggested: SUGGESTED, overview: OVERVIEW, days: [], topups: [], fallback_quota_usd: 30, unpriced_models: [] };
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
});

const show = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <AdminBudgetPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );

it("unset: only three fields to fill, no state shown", async () => {
  show();
  const total = await screen.findByLabelText("年度總額");
  expect(total).toHaveValue("");
  expect(screen.getByLabelText("開始日")).toHaveValue("2026-01-01");
  expect(screen.queryByText("偏緊")).toBeNull();
  expect(screen.getByRole("button", { name: "儲存" })).toBeDisabled();
  expect(screen.getByText(/每人每月用固定上限/)).toBeInTheDocument();
});

it("preview shows the result without saving", async () => {
  show();
  fireEvent.change(await screen.findByLabelText("年度總額"), { target: { value: "38400" } });
  fireEvent.click(screen.getByRole("button", { name: "預覽" }));
  expect(await screen.findByText("偏緊")).toBeInTheDocument();
  expect(screen.getByText(/尚未儲存/)).toBeInTheDocument();
  expect(sent).toHaveLength(1);
  expect(sent[0]?.url).toContain("/admin/budget/preview");
  expect(sent[0]?.body).toEqual({ ...SUGGESTED, total_amount: 38400 });
});

it("changing a field after a preview clears it", async () => {
  show();
  const total = await screen.findByLabelText("年度總額");
  fireEvent.change(total, { target: { value: "38400" } });
  fireEvent.click(screen.getByRole("button", { name: "預覽" }));
  await screen.findByText("偏緊");
  fireEvent.change(total, { target: { value: "50000" } });
  expect(screen.queryByText("偏緊")).toBeNull();
});

it("saves, then shows state, forecast and how many would be affected", async () => {
  show();
  fireEvent.change(await screen.findByLabelText("年度總額"), { target: { value: "38400" } });
  fireEvent.click(screen.getByRole("button", { name: "儲存" }));
  await waitFor(() => expect(sent.map((s) => s.method)).toEqual(["PUT"]));
  expect(await screen.findByText("偏緊")).toBeInTheDocument();
  expect(screen.queryByText(/尚未儲存/)).toBeNull();
  expect(screen.getByText(/2026 年 10 月/)).toBeInTheDocument();
  expect(screen.getByText(/2 人/)).toBeInTheDocument();
});

it("explains missing setup and too little data", async () => {
  current = {
    config: { ...SUGGESTED, total_amount: 38400 }, suggested: SUGGESTED, days: [], topups: [], fallback_quota_usd: 30, unpriced_models: [],
    overview: { ...OVERVIEW, state: "ample", month_forecast_usd: null, runs_out_on: null, enough_data: false, everyday_configured: false, unpriced_calls: 4 },
  };
  show();
  expect(await screen.findByText("充裕")).toBeInTheDocument();
  expect(screen.getByText(/資料太少/)).toBeInTheDocument();
  expect(screen.getByText(/還沒有設定主力模型/)).toBeInTheDocument();
  expect(screen.getByText(/4 筆/)).toBeInTheDocument();
});

it("turning it on is explicit, warns about unpriced models, and shows top-ups", async () => {
  current = {
    config: { ...SUGGESTED, total_amount: 38400 }, suggested: SUGGESTED, days: [], overview: OVERVIEW,
    topups: [{ id: "t1", email: "w@x.com", display_name: "王老師", amount_usd: 4, purpose: "科展資料分析", created_at: "2026-03-01T00:00:00Z" }],
    fallback_quota_usd: 30, unpriced_models: ["azure/new-model"],
  };
  show();
  const sw = await screen.findByRole("switch", { name: /啟用年度預算/ });
  expect(sw).not.toBeChecked();
  expect(screen.getByText("科展資料分析")).toBeInTheDocument();
  expect(screen.queryByText(/azure\/new-model/)).toBeNull();
  fireEvent.click(sw);
  expect(screen.getByText(/關閉或不在預算期間/)).toBeInTheDocument();
  expect(screen.getByText(/azure\/new-model/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "儲存" }));
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]?.body.enforce).toBe(true);
});

it("says a lower quota waits for next month", async () => {
  current = { config: { ...SUGGESTED, total_amount: 38400 }, suggested: SUGGESTED, overview: OVERVIEW, days: [], topups: [], fallback_quota_usd: 30, unpriced_models: [] };
  show();
  expect(await screen.findByText(/本月每人的額度是 US\$12\.00/)).toBeInTheDocument();
  expect(screen.getByText(/應該是 US\$8\.00.*下個月 1 日/)).toBeInTheDocument();
});

it("asks for no amount or dates when the suppliers have them", async () => {
  current = {
    config: { ...SUGGESTED, total_amount: 38400 }, suggested: SUGGESTED, overview: OVERVIEW, days: [], topups: [],
    fallback_quota_usd: 30, unpriced_models: [], total_from_suppliers: true, period_from_suppliers: true,
  };
  show();
  expect(await screen.findByText(/總額與起訖日來自/)).toBeInTheDocument();
  for (const name of ["年度總額", "幣別", "開始日", "結束日"]) expect(screen.queryByLabelText(name)).toBeNull();
  expect(screen.getByRole("button", { name: "儲存" })).toBeEnabled();
});

it("without an annual budget there is one fixed limit per person, never per model", async () => {
  current = { config: { ...SUGGESTED, total_amount: 38400 }, suggested: SUGGESTED, overview: OVERVIEW, days: [], topups: [], fallback_quota_usd: 30, unpriced_models: [] };
  show();
  expect(await screen.findByLabelText("沒有年度預算時，每人每月上限（美元）")).toBeInTheDocument();
  expect(screen.getByText("空白＝US$30。")).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/每個模型各有/);
});
