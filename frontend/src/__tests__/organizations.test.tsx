import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AdminRoute } from "@/components/admin-route";
import { AppShell } from "@/components/app-shell";
import { AuthProvider } from "@/contexts/auth";
import { MoneyProvider } from "@/contexts/money";
import { ORG_SECTIONS } from "@/lib/admin-sections";
import { chooseOrg } from "@/lib/api-client";
import { AdminGroupsPage } from "@/routes/admin/groups";
import { AdminMemberDetailPage } from "@/routes/admin/member-detail";
import { AdminMembersPage } from "@/routes/admin/members";
import { AdminOrganizationDetailPage, MyOrganizationPage } from "@/routes/admin/organization-detail";
import { AdminOrganizationsPage } from "@/routes/admin/organizations";

const org = (id: string, name: string, more = {}) => ({
  id, name, is_default: id === "o1", disabled: false, created_at: "2026-12-29T00:00:00Z", member_count: 2, admins: [], ...more,
});
const A = org("o1", "甲校");
const B = org("o2", "乙校");
const person = (id: string, org_id: string, more = {}) => ({
  id, email: `${id}@x`, display_name: null, provider: "local_password", status: "active", is_admin: false,
  is_org_admin: false, created_at: "2026-12-29T00:00:00Z", has_password: true, groups: [], org_id, ...more,
});
const PEOPLE = [person("p1", "o1"), person("p2", "o2"), person("boss2", "o2", { is_org_admin: true })];
const GROUPS = [{ id: "g1", org_id: "o2", name: "丙組", note: null, starts_at: null, ends_at: null, active: true,
  member_count: 1, total_usd: null, share_usd: null, used_usd: 0, open_max_usd: null, open_max_count: null }];
const PLATFORM = { id: "root", email: "root@x", is_admin: true };
const ORG_ADMIN = { id: "boss2", email: "boss2@x", is_admin: false, is_org_admin: true };

type Call = { method: string; url: string; body: unknown };

function show(path: string, me: object, orgs: object[], replies: Record<string, unknown> = {}) {
  const calls: Call[] = [];
  const all: Record<string, unknown> = {
    "GET /me": me, "GET /me/exchange-rate": { twd_per_usd: 32 }, "GET /admin/organizations": orgs,
    "GET /admin/members": PEOPLE, "GET /admin/groups": GROUPS, "GET /admin/catalog/models": [], ...replies,
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : null });
    const reply = all[`${method} ${url.split("?")[0]}`];
    return new Response(JSON.stringify(reply ?? []), { headers: { "Content-Type": "application/json" } });
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider>
          <Routes>
            <Route element={<MoneyProvider><AppShell /></MoneyProvider>}>
              <Route element={<AdminRoute />}>
                <Route path="/admin" element={<p>平台總覽</p>} />
                <Route path="/admin/providers" element={<p>供應商頁</p>} />
                <Route path="/admin/member" element={<AdminMembersPage />} />
                <Route path="/admin/member/:id" element={<AdminMemberDetailPage />} />
                <Route path="/admin/group" element={<AdminGroupsPage />} />
                <Route path="/admin/organization" element={<MyOrganizationPage />} />
                <Route path="/admin/organizations" element={<AdminOrganizationsPage />} />
                <Route path="/admin/organizations/:id" element={<AdminOrganizationDetailPage />} />
              </Route>
            </Route>
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { calls, user: userEvent.setup() };
}

afterEach(() => {
  chooseOrg(null);
  vi.restoreAllMocks();
});

describe("one organisation only", () => {
  it.each(["/admin/member", "/admin/group"])("%s says nothing about organisations", async (path) => {
    const { calls } = show(path, PLATFORM, [A]);
    await screen.findByText(path.endsWith("group") ? "丙組" : "p1@x");
    await waitFor(() => expect(calls.some((c) => c.url === "/admin/organizations")).toBe(true));
    expect(screen.queryByText("甲校")).toBeNull();
    expect(screen.queryByLabelText("顯示哪個組織")).toBeNull();
  });
});

describe("a platform admin with several", () => {
  it("sees whose each member and group is", async () => {
    show("/admin/member", PLATFORM, [A, B]);
    const row = (await screen.findByText("p2@x")).closest("tr")!;
    expect(await within(row).findByText("乙校")).toBeInTheDocument();
  });

  it("can narrow everything to one", async () => {
    const { calls, user } = show("/admin/group", PLATFORM, [A, B]);
    await user.selectOptions(await screen.findByLabelText("顯示哪個組織"), "乙校");
    await waitFor(() => expect(calls.some((c) => c.url === "/admin/groups?org_id=o2")).toBe(true));
    await user.click(screen.getByRole("button", { name: "新增群組" }));
    await user.type(screen.getByLabelText("名稱"), "丁組");
    await user.click(screen.getByRole("button", { name: "建立" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")?.url).toBe("/admin/groups?org_id=o2"));
  });

  it("creates one, and turning one off says what happens first", async () => {
    const { calls, user } = show("/admin/organizations", PLATFORM, [A], {
      "POST /admin/organizations": B, "GET /admin/organizations/o2": B,
      "PATCH /admin/organizations/o2": { ...B, disabled: true },
    });
    await user.click(await screen.findByRole("button", { name: "新增組織" }));
    await user.type(screen.getByLabelText("名稱"), "乙校");
    await user.click(screen.getByRole("button", { name: "建立" }));
    await user.click(await screen.findByRole("button", { name: "停用" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("2 位成員會立即無法登入");
    await user.click(screen.getByRole("button", { name: "確認" }));
    expect(await screen.findByText("已停用")).toBeInTheDocument();
    expect(calls.filter((c) => c.method !== "GET").map((c) => c.body)).toEqual([{ name: "乙校" }, { disabled: true }]);
  });

  it("does not offer to turn off the default one", async () => {
    show("/admin/organizations/o1", PLATFORM, [A, B], { "GET /admin/organizations/o1": A });
    await screen.findByRole("button", { name: "改名" });
    expect(screen.queryByRole("button", { name: "停用" })).toBeNull();
  });

  it("names an admin from that organisation's own people", async () => {
    const { calls, user } = show("/admin/organizations/o2", PLATFORM, [A, B], {
      "GET /admin/organizations/o2": B, "POST /admin/organizations/o2/admins": { ...B, admins: [PEOPLE[1]] },
    });
    await user.click(await screen.findByRole("button", { name: "指定管理者" }));
    await user.type(screen.getByLabelText("搜尋成員"), "p2");
    await user.click(await screen.findByRole("button", { name: "指定" }));
    await waitFor(() => expect(screen.queryByLabelText("搜尋成員")).toBeNull());
    expect(calls.some((c) => c.url === "/admin/members?org_id=o2")).toBe(true);
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ member_id: "p2" });
  });
});

describe("someone who runs one organisation", () => {
  const mine = { "GET /admin/organization": { ...B, admins: [PEOPLE[2]] } };

  it("starts from their own, with only the pages open to them", async () => {
    show("/admin", ORG_ADMIN, [], mine);
    expect(await screen.findByRole("heading", { name: "乙校" })).toBeInTheDocument();
    expect(screen.queryByText("平台總覽")).toBeNull();
    expect(screen.queryByRole("link", { name: "模型" })).toBeNull();
    expect(screen.queryByRole("button", { name: "改名" })).toBeNull();
    expect(ORG_SECTIONS.flatMap((s) => s.pages.map((p) => p.label))).toEqual(
      ["我的組織", "用量", "逐筆記錄", "稽核紀錄", "成員", "群組", "自動加入規則"]);
  });

  it("cannot open a platform page", async () => {
    show("/admin/providers", ORG_ADMIN, []);
    expect(await screen.findByText("無權限查看")).toBeInTheDocument();
  });

  it("is not asked about platform things on a member's page", async () => {
    const { calls } = show("/admin/member/p2", ORG_ADMIN, []);
    await screen.findByRole("heading", { name: "p2@x" });
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/credentials"))).toBe(true));
    expect(calls.filter((c) => /allocations|visible-models|catalog|organizations/.test(c.url))).toEqual([]);
  });

  it("is not offered what the server would refuse", async () => {
    const { user } = show("/admin/member", ORG_ADMIN, []);
    const row = (await screen.findByText("p2@x")).closest("tr")!;
    await user.click(within(row).getAllByRole("button").at(-1)!);
    expect(await screen.findByRole("menuitem", { name: "停用" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /管理員|刪除/ })).toBeNull();
  });
});
