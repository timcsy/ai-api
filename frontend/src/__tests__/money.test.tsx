import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { CurrencySwitch } from "@/components/currency-switch";
import { MoneyProvider, useMoney } from "@/contexts/money";
import { formatCost } from "@/lib/money";

function Amounts() {
  const { format } = useMoney();
  return <p>{`${format(1234.5)} / ${format(0.0004, { fine: true })}`}</p>;
}

function show(url: string, rate: number | null) {
  vi.spyOn(globalThis, "fetch").mockImplementation(
    async () =>
      new Response(JSON.stringify({ twd_per_usd: rate }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
  );
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[url]}>
        <MoneyProvider>
          <CurrencySwitch />
          <Amounts />
        </MoneyProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

it("switches every amount at once, without asking the server, and remembers it", async () => {
  const first = show("/admin", 32);
  expect(await screen.findByText("NT$39,504 / NT$0.0128")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "美金" }));
  expect(screen.getByText("US$1,234.50 / US$0.0004")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "美金" })).toHaveAttribute("aria-pressed", "true");
  expect(vi.mocked(fetch)).toHaveBeenCalledTimes(1);
  first.unmount();
  show("/admin/member", 32);
  await screen.findByRole("group", { name: "顯示幣別" });
  expect(screen.getByText(/US\$1,234\.50/)).toBeInTheDocument();
});

it("members see TWD whatever an admin chose for the admin area", async () => {
  localStorage.setItem("ai-api:currency", "USD");
  show("/dashboard", 32);
  expect(await screen.findByText(/NT\$39,504/)).toBeInTheDocument();
});

it("without a rate shows USD and says where to set one", async () => {
  show("/admin", null);
  expect(await screen.findByRole("link", { name: /設定匯率/ })).toHaveAttribute(
    "href",
    "/admin/observability/budget",
  );
  expect(screen.getByText(/US\$1,234\.50/)).toBeInTheDocument();
});

it("never shows a real cost as zero", () => {
  expect(formatCost(0.0001, 32)).toBe("不到 NT$0.1");
  expect(formatCost(0.004, null)).toBe("不到 US$0.01");
  expect(formatCost(0, 32)).toBe("NT$0");
  expect(formatCost(0.1, 32)).toBe("NT$3.2");
  expect(formatCost(0.075, null, { exact: true })).toBe("US$0.075");
});

it("no screen formats money by itself", () => {
  const files = import.meta.glob<string>("../**/*.tsx", { query: "?raw", import: "default", eager: true });
  const own = Object.entries(files)
    .filter(([path, src]) => !path.startsWith("./") && (/toFixed\(/.test(src) || />\$\{/.test(src)))
    .map(([path]) => path);
  expect(own).toEqual([]);
});
