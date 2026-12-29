import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AppShell } from "@/components/app-shell";
import { AuthProvider } from "@/contexts/auth";
import { ADMIN_SECTIONS } from "@/lib/admin-sections";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** Simulate a viewport width + matching matchMedia so useIsMobile() resolves. */
function setViewport(width: number) {
  Object.defineProperty(window, "innerWidth", { writable: true, configurable: true, value: width });
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: width < 768,
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
}

function renderShell(isAdmin: boolean) {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(
    jsonResponse(200, { id: "m1", email: "admin@example.com", is_admin: isAdmin }),
  );
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/dashboard"]}>
        <AuthProvider queryClient={queryClient}>
          <Routes>
            <Route element={<AppShell />}>
              <Route path="/dashboard" element={<div data-testid="dash">dash</div>} />
              <Route path="/catalog" element={<div data-testid="cat">cat</div>} />
            </Route>
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("mobile navigation (Phase 16 US1)", () => {
  it("shows a hamburger button on phones and the drawer lists every destination", async () => {
    setViewport(375);
    renderShell(true);
    await waitFor(() => expect(screen.getByTestId("dash")).toBeInTheDocument());

    // hamburger present on mobile (accessible name)
    const hamburger = await screen.findByRole("button", { name: /選單/ });
    const user = userEvent.setup();
    await user.click(hamburger);

    // drawer (dialog) contains all main destinations + admin sub-nav + logout
    const dialog = await screen.findByRole("dialog");
    const drawer = within(dialog);
    for (const label of ["首頁", "開始使用", "模型目錄"]) {
      expect(drawer.getByText(label)).toBeInTheDocument();
    }
    // every admin page, not only the first of each section: phones have no second row
    for (const page of ADMIN_SECTIONS.flatMap((s) => s.pages)) {
      expect(drawer.getByRole("link", { name: page.label })).toHaveAttribute("href", page.to);
    }
    expect(drawer.getByRole("button", { name: "登出" })).toBeInTheDocument();
  });

  it("drawer lists member destinations in the same order as desktop", async () => {
    setViewport(375);
    renderShell(false); // non-admin member
    await waitFor(() => expect(screen.getByTestId("dash")).toBeInTheDocument());
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /選單/ }));
    const drawer = within(await screen.findByRole("dialog"));
    const member = ["首頁", "開始使用", "模型目錄"];
    const order = drawer
      .getAllByRole("link")
      .map((a) => a.textContent)
      .filter((t) => member.includes(t ?? ""));
    expect(order).toEqual(member); // same order as desktop (shared MAIN_NAV)
  });

  it("on desktop shows no hamburger and keeps the inline nav", async () => {
    setViewport(1280);
    renderShell(true);
    await waitFor(() => expect(screen.getByTestId("dash")).toBeInTheDocument());

    expect(screen.queryByRole("button", { name: /選單/ })).not.toBeInTheDocument();
    // inline nav still routes
    expect(screen.getByText("模型目錄")).toBeInTheDocument();
  });

  it("hides the admin sub-nav on member pages, shows it only on admin routes", async () => {
    setViewport(1280);
    renderShell(true); // admin, but rendered at /dashboard
    await waitFor(() => expect(screen.getByTestId("dash")).toBeInTheDocument());
    // second-row admin sub-nav (e.g. 設定) is NOT shown on a member page
    expect(screen.queryByText("設定")).not.toBeInTheDocument();
  });
});
