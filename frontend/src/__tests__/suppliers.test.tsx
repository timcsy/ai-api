import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { Suppliers } from "@/components/suppliers";
import { Toaster } from "@/components/ui/toaster";
import { AdminModelPage } from "@/routes/admin/model";

const price = (n: number) => ({ input_per_1k: String(n), output_per_1k: String(n * 5) });
const option = (id: string, supplier: string, more = {}) => ({
  id, name: "gpt-6.1-terra", supplier, credential: `${supplier} key`, price: price(0.001),
  problem: null, same_name: true, times: 1, ...more,
});
const ROW = {
  slug: "azure/gpt-6.1-terra", display_name: "Terra", current_id: "a", price: price(0.001), spent_30d_usd: 12,
  options: [
    option("a", "Azure"),
    option("b", "NMKING", { price: price(0.00128), times: 1.28 }),
    option("c", "Other", { price: null, times: null, problem: "還沒填每點多少台幣，無法計算價格" }),
    option("d", "NMKING", { name: "gpt-5.6-luna", same_name: false }),
  ],
};
const LISTED = {
  slug: ROW.slug, display_name: "Terra", status: "active", default_access: "open", allowed_groups: [], denied_groups: [],
  visibility: { visible_member_count: 3, total_active_members: 3, provider_has_credential: true },
};
const CATALOG = { "GET /admin/catalog/models": [[LISTED]] };
const SUPPLIER = {
  id: "s1", name: "Azure", enabled: true, amount: 320, currency: "TWD", start_date: "2027-01-01", end_date: "2027-12-31",
  points_per_usd: null, twd_per_point: null, amount_usd: 10, spent_usd: 4, percent: 40, runs_out_on: "2027-08-01",
  credentials: [{
    id: "k1", label: "main", provider: "openai", status: "active",
    models: [
      { id: "m1", name: "gpt-6.1-terra", used_by: ["Terra"], price: price(0.001) },
      { id: "m2", name: "spare", used_by: [], price: null },
    ],
  }],
};

function show(page: React.ReactElement, answers: Record<string, unknown[]>) {
  const sent: { key: string; body: unknown }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const path = String(input).replace(/^.*\/admin/, "/admin").split("?")[0];
    const key = `${(init?.method ?? "GET").toUpperCase()} ${path}`;
    if (init?.body) sent.push({ key, body: JSON.parse(String(init.body)) });
    else if (!key.startsWith("GET")) sent.push({ key, body: null });
    const queue = answers[key];
    const body = queue ? (queue.length > 1 ? queue.shift() : queue[0]) : {};
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>{page}<Toaster /></MemoryRouter>
    </QueryClientProvider>,
  );
  return sent;
}

it("switches in two clicks, showing both prices", async () => {
  const sent = show(<AdminModelPage />, {
    ...CATALOG, "GET /admin/model-sources": [{ models: [ROW] }],
    "PUT /admin/model-sources": [{ ok: true }],
  });
  await userEvent.click(await screen.findByRole("button", { name: /改用 NMKING.*貴 28%/ }));
  const dialog = await screen.findByRole("alertdialog");
  expect(within(dialog).getByText("US$1")).toBeInTheDocument();
  expect(within(dialog).getByText("US$1.28")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "測試並切換" }));
  await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
  expect(sent).toEqual([{
    key: "PUT /admin/model-sources",
    body: { slug: ROW.slug, supplier_model_id: "b", acknowledge_billable: false },
  }]);
});

it("says why nothing was switched", async () => {
  show(<AdminModelPage />, {
    ...CATALOG, "GET /admin/model-sources": [{ models: [ROW] }],
    "PUT /admin/model-sources": [{ ok: false, message: "model not found" }],
  });
  await userEvent.click(await screen.findByRole("button", { name: /改用 NMKING/ }));
  await userEvent.click(await screen.findByRole("button", { name: "測試並切換" }));
  expect(await screen.findByText(/一切照舊。原因：model not found/)).toBeInTheDocument();
});

it("asks before a test that costs money", async () => {
  const sent = show(<AdminModelPage />, {
    ...CATALOG, "GET /admin/model-sources": [{ models: [ROW] }],
    "PUT /admin/model-sources": [{ ok: false, needs_confirmation: true }, { ok: true }],
  });
  await userEvent.click(await screen.findByRole("button", { name: /改用 NMKING/ }));
  await userEvent.click(await screen.findByRole("button", { name: "測試並切換" }));
  await userEvent.click(await screen.findByRole("button", { name: "收費測試並切換" }));
  await waitFor(() => expect(sent).toHaveLength(2));
  expect(sent[1]!.body).toMatchObject({ acknowledge_billable: true });
});

it("explains a supplier that is not ready, and warns about another model", async () => {
  show(<AdminModelPage />, { ...CATALOG, "GET /admin/model-sources": [{ models: [ROW] }] });
  expect(await screen.findByRole("button", { name: /改用 Other/ })).toBeDisabled();
  expect(screen.getByText(/還不能改用 Other：還沒填每點多少台幣/)).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Terra 改接其他模型"), "d");
  expect(await screen.findByText(/會改接「gpt-5.6-luna」/)).toBeInTheDocument();
});

it("shows what is left and keeps a model that is in use", async () => {
  show(<Suppliers />, { "GET /admin/suppliers": [[SUPPLIER]] });
  expect(await screen.findByText(/已用 US\$4\.00（40%）・剩 US\$6\.00/)).toBeInTheDocument();
  expect(screen.getByText(/2027-08-01 用完・2027-12-31 到期/)).toBeInTheDocument();
  expect(screen.getByText("Terra 使用中")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "移除 gpt-6.1-terra" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "移除 spare" })).toBeInTheDocument();
});

it("saves how a supplier charges, and adds a model it offers", async () => {
  const sent = show(<Suppliers />, {
    "GET /admin/suppliers": [[SUPPLIER]],
    "GET /admin/supplier-models/available": [{ names: ["gpt-6.1-terra", "gpt-5.6-luna"] }],
  });
  await userEvent.click(await screen.findByRole("button", { name: "金額與計價" }));
  await userEvent.click(screen.getByRole("switch", { name: "用點數計價" }));
  await userEvent.type(screen.getByLabelText("官方 1 美元收幾點"), "41");
  await userEvent.type(screen.getByLabelText("1 點等於多少台幣"), "1");
  await userEvent.click(screen.getByRole("button", { name: "儲存" }));
  await waitFor(() => expect(sent[0]).toMatchObject({
    key: "PATCH /admin/suppliers/s1", body: { amount: 320, points_per_usd: 41, twd_per_point: 1, enabled: true },
  }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  await userEvent.click(screen.getByRole("button", { name: "加入模型" }));
  await userEvent.click(await screen.findByRole("button", { name: "gpt-5.6-luna" }));
  await userEvent.click(screen.getByRole("button", { name: "加入" }));
  await waitFor(() => expect(sent[1]).toEqual({
    key: "POST /admin/supplier-models", body: { credential_id: "k1", name: "gpt-5.6-luna" },
  }));
});

it("shows the public name, whose model answers, and what it costs in one row", async () => {
  show(<AdminModelPage />, { ...CATALOG, "GET /admin/model-sources": [{ models: [ROW] }] });
  const row = (await screen.findByRole("link", { name: "Terra" })).closest("tr")!;
  expect(within(row).getByText("Azure")).toBeInTheDocument();
  expect(within(row).getByText(/輸入 US\$1/)).toBeInTheDocument();
  expect(within(row).getByText("所有人")).toBeInTheDocument();
});

it("opens a supplier's model under our own name, only after it answered", async () => {
  const sent = show(<AdminModelPage />, {
    ...CATALOG, "GET /admin/model-sources": [{ models: [ROW] }], "GET /admin/suppliers": [[SUPPLIER]],
    "POST /admin/model-sources": [{ ok: false, message: "DeploymentNotFound" }, { ok: true, slug: "openai/spare" }],
  });
  await userEvent.click(await screen.findByRole("button", { name: "加入模型" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(await within(dialog).findByRole("button", { name: /spare/ }));
  expect(within(dialog).queryByRole("button", { name: /terra/ })).not.toBeInTheDocument();
  const name = within(dialog).getByLabelText("對外顯示的名稱");
  await userEvent.clear(name);
  await userEvent.type(name, "Spare");
  await userEvent.click(within(dialog).getByRole("button", { name: "測試並開放" }));
  expect(await within(dialog).findByText(/沒有加入。原因：DeploymentNotFound/)).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "測試並開放" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(sent[1]!.body).toEqual({ supplier_model_id: "m2", display_name: "Spare", acknowledge_billable: false });
});

it("the annual budget is the enabled suppliers' amounts, and says who is left out", async () => {
  const other = (id: string, more: object) => ({ ...SUPPLIER, credentials: [], id, ...more });
  show(<Suppliers />, {
    "GET /admin/suppliers": [[
      SUPPLIER,
      other("s2", { name: "NMKING", amount_usd: 5, start_date: null, end_date: "2028-01-31" }),
      other("s3", { name: "Later", amount_usd: 99, enabled: false }),
      other("s4", { name: "Blank", amount: null, amount_usd: null }),
    ]],
  });
  expect(await screen.findByText("US$15.00")).toBeInTheDocument();
  expect(screen.getByText(/Azure＋NMKING 的金額加總，2027-01-01 到 2028-01-31/)).toBeInTheDocument();
  expect(screen.getByText(/Blank 已啟用但沒填金額/)).toBeInTheDocument();
});
