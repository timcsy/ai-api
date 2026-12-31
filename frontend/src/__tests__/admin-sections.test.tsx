import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import appSource from "@/App.tsx?raw";
import { AdminNav } from "@/components/admin-nav";
import { ADMIN_SECTIONS, ORG_SECTIONS, findAdminPage } from "@/lib/admin-sections";

/** Every admin URL the router knows, parameters filled in. */
const routes = [...appSource.matchAll(/<Route path="([^"]+)"(?: element|>)/g)]
  .map((m) => m[1]!)
  .reduce<{ urls: string[]; hub: boolean }>(
    (acc, p) => {
      if (p === "/admin/observability") return { ...acc, hub: true };
      if (p.startsWith("/admin")) acc.urls.push(p);
      else if (acc.hub && !p.startsWith("/") && p !== "*") acc.urls.push(`/admin/observability/${p}`);
      return acc;
    },
    { urls: [], hub: false },
  )
  .urls.map((p) => p.replace(/:\w+/g, "x").replace("*", "azure/x"));

describe("admin sections", () => {
  it("are five, and together list every admin page once", () => {
    expect(ADMIN_SECTIONS.map((s) => s.label)).toEqual(["總覽", "成員", "模型", "預算", "設定"]);
    const pages = ADMIN_SECTIONS.flatMap((s) => s.pages.map((p) => p.to));
    expect(new Set(pages).size).toBe(pages.length);
    expect(pages.filter((p) => !routes.includes(p))).toEqual([]);
  });

  it("leave no admin route without a menu entry", () => {
    expect(routes.length).toBeGreaterThan(15);
    const lost = routes.filter((r) => !r.includes("_legacy") && !findAdminPage(r) && !findAdminPage(r, ORG_SECTIONS));
    expect(lost).toEqual([]);
  });

  it.each([
    ["/admin/group/rules", "自動加入規則"],
    ["/admin/group/2027", "群組"],
    ["/admin/model/prices", "模型"],
    ["/admin/model/azure/gpt", "模型"],
    ["/admin", "總覽"],
  ])("%s highlights %s", (url, label) => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={[url]}>
          <AdminNav />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const pages = screen.getAllByRole("navigation")[1]!;
    expect(within(pages).getByText(label)).toHaveAttribute("aria-current", "page");
  });
});
