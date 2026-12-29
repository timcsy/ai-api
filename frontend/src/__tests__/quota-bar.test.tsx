import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { QuotaBar, type Quota } from "@/components/quota-bar";

const BASE: Quota = {
  status: "counting", percent: 38, enforced: true, resets_on: "2027-02-01", starts_on: null,
  topup: { max_percent: 50, left: 2 },
};
const show = (q: Partial<Quota>, monthCost = "約 NT$96") =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <QuotaBar quota={{ ...BASE, ...q }} monthCost={monthCost} />
    </QueryClientProvider>,
  );

it("shows one percentage, when it starts over and what happens at 100%", () => {
  show({});
  expect(screen.getByText("38%")).toBeInTheDocument();
  expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "38");
  expect(screen.getByText(/2 月 1 日重新計算/)).toBeInTheDocument();
  expect(screen.getByText(/主力模型照常可用/)).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/\$|進階|分配/);
});

it("says it is only a reminder while limits are off, even above 100%", () => {
  show({ enforced: false, percent: 130, topup: null });
  expect(screen.getByText("130%")).toBeInTheDocument();
  expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "100");
  expect(screen.getByText(/目前只提醒，不會停用/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
});

it("shows the cost and start date instead of a made-up percentage", () => {
  const { unmount } = show({ status: "not_started", percent: null, enforced: false, starts_on: "2027-01-01", topup: null });
  expect(screen.getByText("約 NT$96")).toBeInTheDocument();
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
  show({ topup: { max_percent: 50, left: 0 } });
  expect(screen.getByText(/加額次數已用完/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
});
