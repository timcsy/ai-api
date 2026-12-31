import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { AdminAuditPage } from "@/routes/admin/audit";

afterEach(() => vi.restoreAllMocks());

it("names people instead of showing their ids", async () => {
  const row = { target_type: null, target_id: null, source_ip: null, request_id: null, created_at: "2026-12-31T00:00:00Z", details: null, redacted_message: null };
  const body = {
    rows: [
      { ...row, id: "1", event_type: "login_success", actor_type: "member", actor_id: "m1" },
      { ...row, id: "2", event_type: "key_idle", actor_type: "system", actor_id: null, target_type: "credential", target_id: "k1", details: { member_id: "m2" } },
    ],
    people: { m1: { email: "a@x.com", display_name: "小明" }, m2: { email: "b@x.com", display_name: "小華" } },
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) =>
    new Response(JSON.stringify(String(input).includes("/admin/audit?") ? body : []), { status: 200, headers: { "Content-Type": "application/json" } }));
  render(<QueryClientProvider client={new QueryClient()}><AdminAuditPage /></QueryClientProvider>);
  expect(await screen.findByText("小明")).toBeInTheDocument();
  expect(screen.getByText("小華")).toBeInTheDocument();
  expect(screen.getByText("k1")).toBeInTheDocument();
  expect(screen.queryByText("m1")).toBeNull();
});
