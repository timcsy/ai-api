import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuthProvider } from "@/contexts/auth";
import { DashboardPage } from "@/routes/dashboard";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const ME = { id: "m", email: "alice@x.com", provider: "local_password" };

function renderDashboard(opts: {
  models?: unknown[];
  credentials?: unknown[];
  at?: string;
} = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = typeof input === "string" ? input : (input as Request).url;
    if (url.endsWith("/me")) return jsonResponse(200, ME);
    if (url.endsWith("/me/models")) return jsonResponse(200, opts.models ?? []);
    if (url.endsWith("/me/credentials")) return jsonResponse(200, opts.credentials ?? []);
    if (url.includes("/me/usage")) return jsonResponse(200, USAGE);
    return jsonResponse(404, { error: {} });
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[opts.at ?? "/dashboard"]}>
        <AuthProvider queryClient={qc}>
          <Routes>
            <Route path="/dashboard" element={<DashboardPage />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => vi.restoreAllMocks());

const USAGE = { from: "", to: "", summary: { total_tokens: 1500, prompt_tokens: 1000, completion_tokens: 500, reasoning_tokens: 0, cached_tokens: 0, total_cost_usd: 1, call_count: 7, has_unpriced: false }, breakdown: [] };

describe("home (spec 062)", () => {
  it("someone without a key is pointed to the start page", async () => {
    renderDashboard();
    expect(await screen.findByText("還沒開始用嗎？")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "開始使用" })).toHaveAttribute("href", "/start");
  });

  it("keeps details closed and unloaded until asked for", async () => {
    renderDashboard({ credentials: [{ id: "c", status: "active" }] });
    expect(await screen.findByText(/換一台電腦/)).toBeInTheDocument();
    expect(screen.getByText("詳細用量")).toBeInTheDocument();
    expect(screen.queryByText("用量圖表")).toBeNull();
    expect(vi.mocked(fetch).mock.calls.some(([u]) => String(u).includes("/me/usage"))).toBe(false);
  });

  it("old usage links open the details", async () => {
    renderDashboard({ at: "/dashboard#usage" });
    expect(await screen.findByText("用量總覽")).toBeInTheDocument();
    expect(screen.getByText("用量圖表")).toBeInTheDocument();
    expect(screen.getByText("用過的模型")).toBeInTheDocument();
  });
});
