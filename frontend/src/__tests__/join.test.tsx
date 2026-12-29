import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { QuotaBar, type Quota } from "@/components/quota-bar";
import { AuthProvider } from "@/contexts/auth";
import { MoneyProvider } from "@/contexts/money";
import { codeState } from "@/lib/my-groups";
import { MyGroupPage } from "@/routes/group";
import { MyGroupsPage } from "@/routes/groups";
import { JoinPage } from "@/routes/join";

type Call = { method: string; path: string; body: unknown };
const reply = (status: number, body: unknown) =>
  status === 204
    ? new Response(null, { status })
    : new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function serve(replies: Record<string, [number, unknown] | (() => [number, unknown])>): Call[] {
  const calls: Call[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = new URL(String(input), "http://x");
    const method = init?.method ?? "GET";
    calls.push({ method, path: url.pathname + url.search, body: init?.body ? JSON.parse(String(init.body)) : null });
    const r = replies[`${method} ${url.pathname}`];
    const [status, body] = typeof r === "function" ? r() : (r ?? [404, { error: { code: "x", message: "x" } }]);
    return reply(status, body);
  });
  return calls;
}

function show(path: string) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider queryClient={queryClient}>
          <MoneyProvider>
            <Routes>
              <Route path="/join" element={<JoinPage />} />
              <Route path="/groups" element={<MyGroupsPage />} />
              <Route path="/groups/:id" element={<MyGroupPage />} />
              <Route path="/start" element={<p>START</p>} />
              <Route path="/dashboard" element={<p>HOME</p>} />
            </Routes>
          </MoneyProvider>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

afterEach(() => vi.restoreAllMocks());

const FOUND = { group: "寒假研習", note: "帶筆電", starts_at: null, ends_at: "2027-01-20T09:00:00Z", new_accounts: true };
const NOBODY: [number, unknown] = [401, { detail: { error: { code: "unauthorized", message: "session required" } } }];

describe("joining with a code", () => {
  it("goes from a link to a working account without an email", async () => {
    let signedIn = false;
    const calls = serve({
      "GET /me": () => (signedIn ? [200, { id: "m", email: "ming-k7f2" }] : NOBODY),
      "POST /auth/join/check": [200, FOUND],
      "POST /auth/join/account": () => {
        signedIn = true;
        return [201, { login_name: "ming-k7f2" }];
      },
    });
    const user = show("/join#ABCDE-23456");
    expect(await screen.findByText("加入「寒假研習」")).toBeInTheDocument();
    expect(screen.queryByLabelText(/email/i)).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("你的名稱"), "小明");
    await user.type(screen.getByLabelText("自己設定密碼"), "short");
    expect(screen.getByRole("button", { name: "加入" })).toBeDisabled();
    await user.type(screen.getByLabelText("自己設定密碼"), "-but-longer");
    await user.click(screen.getByRole("button", { name: "加入" }));
    // The login name stays on screen until they say they have it.
    expect(await screen.findByText("ming-k7f2")).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/auth/join/account")?.body).toEqual({
      code: "ABCDE-23456", display_name: "小明", password: "short-but-longer",
    });
    await user.click(screen.getByRole("button", { name: /我記下來了/ }));
    expect(await screen.findByText("START")).toBeInTheDocument();
  });

  it("someone signed in joins with the account they have", async () => {
    const calls = serve({
      "GET /me": [200, { id: "m", email: "amy@x", display_name: "Amy" }],
      "POST /auth/join/check": [200, FOUND],
      "POST /auth/join": [200, { group: "寒假研習" }],
    });
    const user = show("/join#ABCDE-23456");
    await user.click(await screen.findByRole("button", { name: "用這個帳號加入" }));
    expect(await screen.findByText("HOME")).toBeInTheDocument();
    expect(calls.some((c) => c.path === "/auth/join/account")).toBe(false);
  });

  it("says why a code does not work", async () => {
    serve({ "GET /me": NOBODY, "POST /auth/join/check": [410, { error: { code: "code_full", message: "這個加入碼的人數已滿，請找主辦人。" } }] });
    const user = show("/join");
    await user.type(screen.getByLabelText("加入碼"), "abcde23456");
    await user.click(screen.getByRole("button", { name: "下一步" }));
    expect(await screen.findByText(/人數已滿/)).toBeInTheDocument();
  });
});

const GROUP = {
  id: "g1", name: "寒假研習", note: null, starts_at: null, ends_at: "2099-01-20T09:00:30Z", active: true,
  total_usd: 20, new_accounts: true, can_shorten: false, used_percent: 12,
  members: [
    { id: "b", login_name: "boss", display_name: "主辦", is_manager: true, is_temporary: false, can_reset: false, percent: 0, joined_at: "" },
    { id: "t", login_name: "ming-k7f2", display_name: "小明", is_manager: false, is_temporary: true, can_reset: true, percent: 40, joined_at: "" },
    { id: "a", login_name: "amy@x", display_name: "Amy", is_manager: false, is_temporary: false, can_reset: false, percent: 5, joined_at: "" },
  ],
};
const CODE = { id: "c1", code: "ABCDE-23456", max_uses: 30, uses: 2, expires_at: "2099-01-20T09:00:30Z", disabled: false };
const ME: [number, unknown] = [200, { id: "b", email: "boss" }];

describe("running a group", () => {
  const base = { "GET /me": ME, "GET /me/groups/g1": [200, GROUP], "GET /me/groups/g1/codes": [200, [CODE]] } as const;

  it("makes a code that ends exactly with the group", async () => {
    const calls = serve({ ...base, "POST /me/groups/g1/codes": [201, CODE] } as never);
    const user = show("/groups/g1");
    await user.click(await screen.findByRole("button", { name: "產生加入碼" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ max_uses: 30, expires_at: GROUP.ends_at }));
    expect(screen.getByText("已加入 2／30 人", { exact: false })).toBeInTheDocument();
  });

  it("offers a reset only where the server allows it, and shows the password once", async () => {
    serve({ ...base, "POST /me/groups/g1/members/t/password": [200, { password: "abcde-fghjk" }] } as never);
    const user = show("/groups/g1");
    await screen.findByText("小明");
    expect(screen.getAllByRole("button", { name: /重設/ })).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "移出 boss" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "重設 ming-k7f2 的密碼" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "重設" }));
    expect(await screen.findByText("abcde-fghjk")).toBeInTheDocument();
  });

  it("a leaked code can be switched off with or without the people it let in", async () => {
    const calls = serve({ ...base, "DELETE /me/groups/g1/codes/c1": [200, { removed: 2 }] } as never);
    const user = show("/groups/g1");
    await user.click(await screen.findByRole("button", { name: "停用 ABCDE-23456" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "停用並移出 2 人" }));
    await waitFor(() => expect(calls.at(-1)).toBeDefined());
    expect(calls.find((c) => c.method === "DELETE")?.path).toBe("/me/groups/g1/codes/c1?remove_joined=true");
  });

  it("opens a group for no more than allowed, in the currency shown", async () => {
    const calls = serve({
      "GET /me": ME,
      "GET /me/exchange-rate": [200, { twd_per_usd: 32 }],
      "GET /me/groups": [200, { groups: [], can_open: { max_usd: 10, left: 1 } }],
      "POST /me/groups": [201, { ...GROUP, id: "g9" }],
    });
    const user = show("/groups");
    await user.click(await screen.findByRole("button", { name: "開設群組" }));
    await user.type(screen.getByLabelText("名稱"), "小班");
    await user.type(screen.getByLabelText("結束時間"), "2099-01-01T10:00");
    const total = screen.getByLabelText(/總額度/);
    expect(total).toHaveValue("320");
    await user.clear(total);
    await user.type(total, "321");
    expect(screen.getByText("超過上限。")).toBeInTheDocument();
    await user.clear(total);
    await user.type(total, "160");
    await user.click(screen.getByRole("button", { name: "開設" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ name: "小班", total_usd: 5 }));
  });

  it("knows when a code no longer lets anyone in", () => {
    const now = Date.parse("2027-01-01T00:00:00Z");
    expect(codeState(CODE, now)).toBeNull();
    expect(codeState({ ...CODE, uses: 30 }, now)).toBe("人數已滿");
    expect(codeState({ ...CODE, expires_at: "2026-12-31T00:00:00Z" }, now)).toBe("已過期");
    expect(codeState({ ...CODE, disabled: true }, now)).toBe("已停用");
  });
});

describe("one percentage for every source", () => {
  const group = { kind: "group" as const, name: "寒假研習", percent: 40, expires_on: "2027-01-20T09:00:00Z", note: null };
  const personal = { kind: "personal" as const, name: null, percent: 10, expires_on: "2027-01-01", note: null };
  const q: Quota = { status: "counting", percent: 20, enforced: true, resets_on: "2027-01-01", starts_on: null, topup: null };
  const bar = (over: Partial<Quota>) =>
    render(
      <QueryClientProvider client={new QueryClient()}>
        <QuotaBar quota={{ ...q, ...over }} monthCost="NT$1" />
      </QueryClientProvider>,
    );

  it("shows where it comes from only when a group is involved", () => {
    const { unmount } = bar({ sources: [personal] });
    expect(screen.queryByText("額度從哪裡來")).not.toBeInTheDocument();
    unmount();
    bar({ sources: [group, personal] });
    expect(screen.getByText("20%")).toBeInTheDocument();
    expect(screen.getByText("額度從哪裡來")).toBeInTheDocument();
    expect(screen.getByText(/先用最快到期的/)).toBeInTheDocument();
  });

  it("does not promise everyday models to someone who only has a group", () => {
    const { unmount } = bar({ sources: [group] });
    expect(screen.getByText("用完後所有模型都會停止。")).toBeInTheDocument();
    expect(screen.queryByText(/重新計算/)).not.toBeInTheDocument();
    unmount();
    bar({ status: "stopped", percent: 100, sources: [{ ...group, percent: 100 }] });
    expect(screen.getByText(/所有模型都已停止/)).toBeInTheDocument();
  });
});
