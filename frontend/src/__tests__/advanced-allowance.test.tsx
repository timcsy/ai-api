import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { AdvancedAllowance, type Allowance } from "@/components/advanced-allowance";

const BASE: Allowance = { state: "ample", limit_usd: 8, used_usd: 8.2, topup_max_usd: 5, topups_left: 2 };
const show = (a: Allowance) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AdvancedAllowance allowance={a} />
    </QueryClientProvider>,
  );

it("shows what is left and that everyday models are not limited", () => {
  show({ ...BASE, used_usd: 3 });
  expect(screen.getByText(/\$3\.00.*\$8\.00/)).toBeInTheDocument();
  expect(screen.getByText(/主力模型不受這個額度限制/)).toBeInTheDocument();
});

it("tops up with a purpose, without asking anyone", async () => {
  const sent: { url: string; body: unknown }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    sent.push({ url: String(input), body: JSON.parse(String(init?.body)) });
    return new Response(JSON.stringify(BASE), { status: 201, headers: { "Content-Type": "application/json" } });
  });
  show(BASE);
  fireEvent.click(screen.getByRole("button", { name: "我要加額" }));
  const submit = screen.getByRole("button", { name: "立即加額" });
  expect(submit).toBeDisabled();
  fireEvent.change(screen.getByLabelText(/用途/), { target: { value: "期末專題報告" } });
  fireEvent.change(screen.getByLabelText(/金額/), { target: { value: "9" } });
  expect(submit).toBeDisabled();
  fireEvent.change(screen.getByLabelText(/金額/), { target: { value: "3" } });
  fireEvent.click(submit);
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]?.url).toContain("/me/budget/topups");
  expect(sent[0]?.body).toEqual({ amount_usd: 3, purpose: "期末專題報告" });
});

it("explains when advanced models are paused or top-ups are used up", () => {
  const { unmount } = show({ ...BASE, state: "saving", limit_usd: 0, topups_left: 0 });
  expect(screen.getByText(/暫停到下個月/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "我要加額" })).toBeNull();
  unmount();
  show({ ...BASE, topups_left: 0 });
  expect(screen.getByText(/加額次數已用完/)).toBeInTheDocument();
});
