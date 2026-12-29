import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { AuthProvider } from "@/contexts/auth";
import { StartPage } from "@/routes/start";

it("offers every tool and manages keys on the same page", async () => {
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const body = String(input).endsWith("/me") ? { id: "m", email: "a@x.com" } : [];
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/start"]}>
        <AuthProvider queryClient={qc}>
          <StartPage />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByRole("heading", { name: "開始使用" })).toBeInTheDocument();
  for (const [name, href] of [["Codex", "/start/codex"], ["GitHub Copilot", "/start/copilot"], ["直接用 API / SDK", "/start/api"]]) {
    expect(screen.getByRole("link", { name })).toHaveAttribute("href", href);
  }
  expect(screen.getByRole("heading", { name: "我的金鑰" })).toBeInTheDocument();
  expect(await screen.findByText("API 端點")).toBeInTheDocument();
  expect(screen.getByText(/顯示一次；系統僅保存雜湊|建立金鑰時/)).toBeInTheDocument(); // one-time-token hint
});
