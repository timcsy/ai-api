import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { MemberExceptions, MemberMoneyCard } from "@/components/member-money";
import { Toaster } from "@/components/ui/toaster";
import { AdminHomePage } from "@/routes/admin/home";
import { AdminMembersPage } from "@/routes/admin/members";
import { AdminUsagePage } from "@/routes/admin/usage";

const OVERVIEW = {
  budget: {
    phase: "active", state: "tight", total_usd: 1200, spent_usd: 300, month_allotment_usd: 100, month_spent_usd: 80,
    month_forecast_usd: 130, runs_out_on: "2099-10", enough_data: true, quota_usd: 5, exhausted: false,
    organizations_usd: 0, unpriced_calls: 0,
  },
  period: { start: "2026-01-01", end: "2099-12-31", enforce: true },
  suppliers: [{ id: "s", name: "Azure", amount_usd: 100, spent_usd: 40, percent: 40, runs_out_on: "2099-08-01", end_date: "2099-12-31" }],
  attention: [
    { kind: "stopped", to: "/admin/member/m1", title: "amy@x：Terra", detail: "用量暴增，已自動暫停", allocation_id: "a1", status: "quarantined" },
    { kind: "unpriced", to: "/admin/model/prices", title: "2 個模型還沒定價", detail: "花費算成 0" },
  ],
  people_near_limit: { used_up: 2, close: 3 },
  refused_7d: { people: 4, calls: 9 },
  spending: {
    days: 30, total_usd: 100,
    people: [{ id: "m1", name: "Amy Lin", email: "amy@x", cost_usd: 60, percent: 60, service: false }], people_count: 8, people_rest_usd: 40,
    models: [{ slug: "azure/terra", name: "Terra", cost_usd: 70, percent: 70 }], models_count: 3, models_rest_usd: 30,
    payers: { personal_usd: 85, group_usd: 10, service_usd: 5, removed_usd: 0 },
  },
};
const money = (more = {}) => ({
  month_usd: 1, personal_usd: 1, group_usd: 0, service_usd: 0, recent_usd: 2, quota_usd: 5, percent: 20,
  top_model: "Terra", last_used_at: "2026-12-30T00:00:00Z", ...more,
});
const person = (id: string) => ({
  id, email: `${id}@x`, provider: "google_oidc", status: "active", is_admin: false,
  created_at: "2026-01-01T00:00:00Z", groups: [],
});
const MONEY = {
  enforced: true, starts_on: null, base_usd: 5,
  members: { quiet: money({ percent: 95 }), heavy: money({ month_usd: 9, group_usd: 4, service_usd: 4 }) },
};

function show(page: React.ReactElement, answers: Record<string, unknown>) {
  const sent: { key: string; body: unknown }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const key = `${init?.method ?? "GET"} ${String(input).replace(/^.*?\/admin/, "/admin").split("?")[0]}`;
    if (!key.startsWith("GET")) sent.push({ key, body: init?.body ? JSON.parse(String(init.body)) : null });
    return new Response(JSON.stringify(answers[key] ?? []), { headers: { "Content-Type": "application/json" } });
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>{page}<Toaster /></MemoryRouter>
    </QueryClientProvider>,
  );
  return sent;
}

it("home says first whether the money lasts, and lists that add up to the total", async () => {
  show(<AdminHomePage />, { "GET /admin/overview": OVERVIEW });
  expect(await screen.findByText(/大約 2099 年 10 月用完/)).toBeInTheDocument();
  expect(screen.getByText("剩 US$900.00")).toBeInTheDocument();
  expect(screen.getByText(/2 人用完、3 人用超過八成/)).toBeInTheDocument();
  expect(screen.getByText("其他 7 人").closest("li")).toHaveTextContent("40%");
  expect(screen.getByText("其他 2 個模型").closest("li")).toHaveTextContent("30%");
  expect(screen.getByText(/群組額度出 US\$10\.00、固定服務用 US\$5\.00/)).toBeInTheDocument();
  expect(screen.getByText(/4 人因為額度用完被擋下，共 9 次/)).toBeInTheDocument();
});

it("home resumes what was stopped without leaving the page", async () => {
  const sent = show(<AdminHomePage />, { "GET /admin/overview": OVERVIEW });
  await userEvent.click(await screen.findByRole("button", { name: "恢復" }));
  await waitFor(() => expect(sent).toEqual([{ key: "POST /admin/allocations/a1/unquarantine", body: null }]));
});

it("home is quiet when nothing needs attention, and works before a budget exists", async () => {
  show(<AdminHomePage />, {
    "GET /admin/overview": { ...OVERVIEW, budget: null, period: null, suppliers: [], attention: [] },
  });
  expect(await screen.findByText("目前沒有需要處理的事")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "設定年度預算" })).toBeInTheDocument();
});

it("members are listed by spending, or by who is about to run out", async () => {
  show(<AdminMembersPage />, { "GET /admin/members": ["quiet", "heavy"].map(person), "GET /admin/members/money": MONEY });
  const order = () => screen.getAllByRole("link", { name: /@x$/ }).map((a) => a.textContent);
  await waitFor(() => expect(screen.getByText("95%")).toBeInTheDocument());
  expect(order()).toEqual(["heavy@x", "quiet@x"]);
  expect(screen.getByText(/其中 US\$8\.00 不算個人額度/)).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("排序"), "percent");
  expect(order()).toEqual(["quiet@x", "heavy@x"]);
  expect(screen.queryByText(/批次開通/)).not.toBeInTheDocument();
});

it("gives one person more this month, and takes it back", async () => {
  const sent = show(<MemberMoneyCard memberId="quiet" />, {
    "GET /admin/members/money": MONEY,
    "GET /admin/members/quiet/money": {
      models: [], sources: [], exceptions: [],
      extras: [
        { id: "e1", amount_usd: 2, purpose: "專題", created_at: "2026-12-01", by_admin: true },
        { id: "e2", amount_usd: 1, purpose: "", created_at: "2026-12-01", by_admin: false },
      ],
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "這個月多給一些" }));
  await userEvent.click(screen.getByRole("button", { name: /^1 個月份/ }));
  await userEvent.type(screen.getByLabelText("原因（選填）"), "比賽");
  await userEvent.click(screen.getByRole("button", { name: "多給" }));
  await waitFor(() => expect(sent).toEqual([
    { key: "POST /admin/members/quiet/extra", body: { amount_usd: 5, note: "比賽" } },
  ]));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  // Only what an admin gave can be taken back.
  await userEvent.click(screen.getByRole("button", { name: "收回" }));
  await waitFor(() => expect(sent[1]!.key).toBe("DELETE /admin/members/quiet/extra/e1"));
});

it("lists only what differs from everyone else", async () => {
  const sent = show(<MemberExceptions memberId="m" />, {
    "GET /admin/members/m/money": {
      models: [], sources: [], extras: [],
      exceptions: [{ id: "x", model: "Terra", status: "paused", service: false }, { id: "y", model: "Luna", status: "active", service: true }],
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "恢復" }));
  await userEvent.click(screen.getByRole("button", { name: "改回一般使用" }));
  await waitFor(() => expect(sent).toEqual([
    { key: "POST /admin/allocations/x/resume", body: null },
    { key: "PATCH /admin/allocations/y", body: { is_service_allocation: false } },
  ]));
});

it("usage leads with money; tokens only on request", async () => {
  const item = (id: string, cost: number, tokens: number) => ({
    group_key: id, display_name: id, prompt_tokens: tokens, completion_tokens: 1, cached_tokens: tokens / 2,
    reasoning_tokens: 0, total_tokens: tokens + 1, total_cost_usd: cost, call_count: 1,
  });
  show(<AdminUsagePage />, { "GET /admin/usage": { items: [item("many-tokens", 1, 1000), item("costly", 3, 10)] } });
  const first = (await screen.findByText("costly")).closest("tr")!;
  expect(within(first).getByText("75%")).toBeInTheDocument();
  expect(first.compareDocumentPosition(screen.getByText("many-tokens")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.queryByText("1,000")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "看 token 明細" }));
  expect(screen.getByText("1,000")).toBeInTheDocument();
});

it("home, usage and members name a person the same way, and either half can be searched", async () => {
  const amy = { ...person("m1"), email: "amy@x", display_name: "Amy Lin" };
  const answers = {
    "GET /admin/overview": OVERVIEW,
    "GET /admin/members": [amy, person("quiet")],
    "GET /admin/members/money": MONEY,
    "GET /admin/usage": { items: [{
      group_key: "m1", display_name: "Amy Lin", email: "amy@x", prompt_tokens: 1, completion_tokens: 1, cached_tokens: 0,
      reasoning_tokens: 0, total_tokens: 2, total_cost_usd: 1, call_count: 1,
    }] },
  };
  for (const page of [<AdminHomePage />, <AdminUsagePage />, <AdminMembersPage />]) {
    cleanup();
    show(page, answers);
    expect(await screen.findByRole("link", { name: "Amy Lin amy@x" })).toHaveAttribute("href", "/admin/member/m1");
  }
  const box = screen.getByPlaceholderText("搜尋名稱或 email");
  for (const term of ["amy l", "amy@"]) {
    await userEvent.clear(box);
    await userEvent.type(box, term);
    await waitFor(() => expect(screen.queryByText("quiet@x")).not.toBeInTheDocument());
    expect(screen.getByText("Amy Lin")).toBeInTheDocument();
  }
});
