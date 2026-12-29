import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { AuthProvider } from "@/contexts/auth";
import { AllocationList } from "@/components/allocation-list";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function setup(allocations: unknown[]) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = typeof input === "string" ? input : (input as Request).url;
    if (url.endsWith("/me")) return jsonResponse(200, { id: "m", email: "u@x.com", provider: "local_password" });
    if (url.endsWith("/me/allocations")) return jsonResponse(200, allocations);
    return jsonResponse(404, { error: {} }); // /me/usage* → degrade
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/allocations"]}>
        <AuthProvider queryClient={qc}>
          <Routes>
            <Route path="/allocations" element={<AllocationList />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const ALLOC = {
  id: "a1", member_id: "m", subject_snapshot: "u@x.com", resource_model: "azure/gpt-5.4-mini",
  display_name: "GPT-5.4 mini", status: "active", created_at: "2026-05-24T00:00:00+00:00",
  revoked_at: null, token_prefix: "aiapi_x", quota_tokens_per_month: null,
  price: { input_per_1k: "0.00015", output_per_1k: "0.0006" },
};

describe("dashboard allocation cards (US1)", () => {
  it("shows display_name as title and slug as secondary", async () => {
    setup([ALLOC]);
    await waitFor(() => expect(screen.getByText("GPT-5.4 mini")).toBeInTheDocument());
    expect(screen.getByText(/azure\/gpt-5\.4-mini/)).toBeInTheDocument();
  });

  it("shows current price per 1M", async () => {
    setup([ALLOC]);
    // 0.00015 per 1k → 0.15 per 1m ; 0.0006 → 0.6
    await waitFor(() => expect(screen.getByText(/輸入 US\$0\.15/)).toBeInTheDocument());
    expect(screen.getByText(/輸出 US\$0\.6/)).toBeInTheDocument();
  });

  it("shows 未定價 when price is null", async () => {
    setup([{ ...ALLOC, price: null }]);
    await waitFor(() => expect(screen.getByText("未定價")).toBeInTheDocument());
  });

  it("falls back to slug when display_name is null", async () => {
    setup([{ ...ALLOC, display_name: null }]);
    await waitFor(() =>
      expect(screen.getAllByText(/azure\/gpt-5\.4-mini/).length).toBeGreaterThan(0),
    );
  });
});

describe("dashboard onboarding (US3)", () => {
  it("points to the start page when nothing was used yet", async () => {
    setup([]);
    const link = await screen.findByRole("link", { name: "開始使用" });
    expect(link).toHaveAttribute("href", "/start");
    expect(screen.queryByRole("button", { name: /領取/ })).not.toBeInTheDocument();
  });

  it("does not show the guide once there is an allocation", async () => {
    setup([ALLOC]);
    await waitFor(() => expect(screen.getByText("GPT-5.4 mini")).toBeInTheDocument());
    expect(screen.queryByText(/還沒有用過任何模型/)).not.toBeInTheDocument();
  });
});
