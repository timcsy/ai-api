import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuthProvider } from "@/contexts/auth";
import { AppDetailPage } from "@/routes/app-detail";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

const AGENT = { slug: "azure/agent", display_name: "Agent GPT", kind: "chat", supports_responses: true, allocation_id: null };
const PLAIN = { slug: "azure/plain", display_name: "Plain GPT", kind: "chat", supports_responses: false, allocation_id: null };

function setup(models: unknown[]) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = typeof input === "string" ? input : (input as Request).url;
    calls.push({ url, init });
    if (url.endsWith("/me")) return jsonResponse(200, { id: "m", email: "u@x.com", provider: "local_password" });
    if (url.endsWith("/me/models")) return jsonResponse(200, models);
    if (url.endsWith("/me/credentials") && init?.method === "POST")
      return jsonResponse(201, { id: "c1", name: "Codex", token: "aiapi_x", token_prefix: "aiapi_x" });
    if (url.endsWith("/me/credentials")) return jsonResponse(200, []);
    return jsonResponse(404, { error: {} });
  });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/start/codex"]}>
        <AuthProvider queryClient={qc}>
          <Routes>
            <Route path="/start/:appId" element={<AppDetailPage />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return calls;
}

afterEach(() => vi.restoreAllMocks());

describe("Codex detail create-key shortcut (Phase 28 US2)", () => {
  it("renders the Codex detail with the one-click install", async () => {
    setup([AGENT]);
    await waitFor(() => expect(screen.getByRole("heading", { name: "Codex" })).toBeInTheDocument());
    expect(screen.getByText(/安裝 Codex/)).toBeInTheDocument();
  });

  it("creates a key from just a name, with no model to pick", async () => {
    const calls = setup([AGENT, PLAIN]);
    const user = userEvent.setup();
    await waitFor(() => expect(screen.getByText("為 Codex 建金鑰")).toBeInTheDocument());
    await user.click(screen.getByText("為 Codex 建金鑰"));
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "建立" }));
    await waitFor(() => {
      const post = calls.find((c) => c.url.endsWith("/me/credentials") && c.init?.method === "POST");
      expect(post).toBeTruthy();
      expect(JSON.parse(post!.init!.body as string)).toEqual({ name: "Codex" });
    });
  });

  it("shows guidance and no create button when no agent-compatible allocation", async () => {
    setup([PLAIN]);
    await waitFor(() => expect(screen.getByText(/沒有可用於 Codex 的模型/)).toBeInTheDocument());
    expect(screen.queryByText("為 Codex 建金鑰")).not.toBeInTheDocument();
  });
});
