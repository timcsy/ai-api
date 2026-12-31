import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { QuotaBar, type Outlook, type Quota } from "@/components/quota-bar";

// Already 1 January in Taiwan, still 31 December in UTC.
beforeEach(() => void vi.spyOn(Date, "now").mockReturnValue(Date.parse("2026-12-31T17:00:00Z")));
afterEach(() => vi.restoreAllMocks());

const BASE: Quota = {
  status: "counting", percent: 38, enforced: true, resets_on: "2027-02-01", starts_on: null,
  topup: { max_percent: 50, left: 2 },
};
const show = (q: Partial<Quota>, outlook: Outlook | null = null) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <QuotaBar quota={{ ...BASE, ...q }} outlook={outlook} />
    </QueryClientProvider>,
  );

it("shows what is left and nothing that invites using it up", () => {
  show({}, { runs_out_on: null, advice: null, suggested_model: null });
  expect(screen.getByText("62%")).toBeInTheDocument();
  expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "62");
  expect(screen.getByText(/夠用到月底/)).toBeInTheDocument();
  expect(screen.getByText(/留給之後的月份和大家/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
  expect(document.body.textContent).not.toMatch(/\$|重新計算|進階|分配/);
});

it("when nearly gone says what still works, when it starts over and offers more", () => {
  show({ percent: 85 });
  expect(screen.getByText(/主力模型照常可用.*02\/01（31 日後）重新計算/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "我要加額" })).toBeInTheDocument();
  expect(screen.queryByText(/最近的速度/)).toBeNull(); // too little to go on
});

it("when it will not last, gives the day and only one thing to change", () => {
  const { unmount } = show({}, { runs_out_on: "2027-01-21", advice: "expensive_model", suggested_model: "Luna" });
  expect(screen.getByText(/大約 01\/21（20 日後）用完/)).toBeInTheDocument();
  expect(screen.getByText(/換成 Luna 最省；重要的工作，仍值得用好的模型/)).toBeInTheDocument();
  expect(screen.queryByText(/開新對話/)).toBeNull();
  unmount();
  show({}, { runs_out_on: "2027-01-21", advice: "long_context", suggested_model: null });
  expect(screen.getByText(/開新對話/)).toBeInTheDocument();
});

it("says today rather than zero days", () => {
  show({}, { runs_out_on: "2027-01-01", advice: null, suggested_model: null });
  expect(screen.getByText(/大約 01\/01（今天）用完/)).toBeInTheDocument();
});

it("says it is only a reminder while limits are off, even above 100%", () => {
  show({ enforced: false, percent: 130, topup: null });
  expect(screen.getByText("0%")).toBeInTheDocument();
  expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "0");
  expect(screen.getByText(/目前只提醒，不會停用/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
});

it("says when it starts instead of a made-up percentage or an amount", () => {
  const { unmount } = show({ status: "not_started", percent: null, enforced: false, starts_on: "2027-01-01", topup: null });
  expect(document.body.textContent).not.toMatch(/\$/);
  expect(screen.getByText(/2027 年 1 月 1 日開始/)).toBeInTheDocument();
  expect(screen.queryByRole("progressbar")).toBeNull();
  unmount();
  show({ status: "not_started", percent: null, enforced: false, topup: null });
  expect(screen.getByText(/額度還沒開始計算/)).toBeInTheDocument();
});

it("explains why other models are paused", () => {
  const { unmount } = show({ status: "saving", topup: null });
  expect(screen.getByText(/只夠大家使用主力模型/)).toBeInTheDocument();
  unmount();
  show({ status: "exhausted", topup: null });
  expect(screen.getByText(/年度預算已用完/)).toBeInTheDocument();
});

it("tops up by percentage with a purpose, without asking anyone", async () => {
  const sent: { url: string; body: unknown }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    sent.push({ url: String(input), body: JSON.parse(String(init?.body)) });
    return new Response(JSON.stringify(BASE), { status: 201, headers: { "Content-Type": "application/json" } });
  });
  show({ percent: 100 });
  fireEvent.click(screen.getByRole("button", { name: "我要加額" }));
  const submit = screen.getByRole("button", { name: "立即加額" });
  expect(submit).toBeDisabled();
  fireEvent.change(screen.getByLabelText(/用途/), { target: { value: "期末專題報告" } });
  for (const bad of ["51", "0", "2.5"]) {
    fireEvent.change(screen.getByLabelText(/加多少/), { target: { value: bad } });
    expect(submit).toBeDisabled();
  }
  fireEvent.change(screen.getByLabelText(/加多少/), { target: { value: "25" } });
  fireEvent.click(submit);
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]?.url).toContain("/me/budget/topups");
  expect(sent[0]?.body).toEqual({ percent: 25, purpose: "期末專題報告" });
});

it("says when top-ups are used up", () => {
  show({ percent: 100, topup: { max_percent: 50, left: 0 } });
  expect(screen.getByText(/加額次數已用完/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
});
