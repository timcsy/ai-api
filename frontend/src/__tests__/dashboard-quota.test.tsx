import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { AuthProvider } from "@/contexts/auth";
import { AllocationList } from "@/components/allocation-list";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const ALLOCATIONS = [
  {
    id: "a1", member_id: "m", subject_snapshot: "u@x.com", resource_model: "gpt-4o-mini",
    status: "active", created_at: "2026-05-24T00:00:00+00:00", revoked_at: null,
    token_prefix: "aiapi_x", quota_tokens_per_month: 50000,
  },
  {
    id: "a2", member_id: "m", subject_snapshot: "u@x.com", resource_model: "gpt-4o",
    status: "active", created_at: "2026-05-24T00:00:00+00:00", revoked_at: null,
    token_prefix: "aiapi_y", quota_tokens_per_month: null,
  },
];

function renderDashboard() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = typeof input === "string" ? input : (input as Request).url;
    if (url.endsWith("/me")) return jsonResponse(200, { id: "m", email: "u@x.com", provider: "local_password" });
    if (url.endsWith("/me/allocations")) return jsonResponse(200, ALLOCATIONS);
    return jsonResponse(404, { error: {} }); // /me/usage?group_by=model (UsageSummary), claimable → degrade
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/allocations"]}>
        <AuthProvider queryClient={qc}>
          <Routes>
            <Route path="/allocations" element={<AllocationList />} />
            <Route path="/dashboard/allocations/:id" element={<div>detail</div>} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

it("never shows a limit per model: the monthly quota covers them all", async () => {
  renderDashboard();
  for (const name of ["gpt-4o-mini", "gpt-4o"]) {
    const card = (await screen.findAllByText(name))[0]!.closest("a")!;
    expect(within(card).queryByText(/上限|本月已用|50,000/)).toBeNull();
  }
});
