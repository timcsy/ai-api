import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { describeConditions } from "@/lib/groups";
import { AdminGroupDetailPage } from "@/routes/admin/group-detail";
import { AdminGroupsPage } from "@/routes/admin/groups";
import { AdminJoinRulesPage } from "@/routes/admin/join-rules";

const base = { note: null, starts_at: null, ends_at: null, active: true };
const G1 = { ...base, id: "g1", name: "甲組", member_count: 1 };
const RULE = {
  id: "r1", name: "學號", conditions: { name_pattern: "^(?:s\\d+)$", email_suffix: ".edu" },
  group_ids: ["g1"], description: null, enabled: true, joined: 2,
};

type Call = { method: string; path: string; body: unknown };

/** Answers by "METHOD path"; records everything that was sent. */
function serve(replies: Record<string, unknown>): Call[] {
  const calls: Call[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const path = new URL(String(input), "http://x").pathname;
    const method = init?.method ?? "GET";
    calls.push({ method, path, body: init?.body ? JSON.parse(String(init.body)) : null });
    const reply = replies[`${method} ${path}`];
    if (reply === undefined) return new Response(null, { status: 204 });
    return new Response(JSON.stringify(reply), { headers: { "Content-Type": "application/json" } });
  });
  return calls;
}

function show(path: string) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/admin/group" element={<AdminGroupsPage />} />
          <Route path="/admin/group/rules" element={<AdminJoinRulesPage />} />
          <Route path="/admin/group/:id" element={<AdminGroupDetailPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

afterEach(() => vi.restoreAllMocks());

describe("groups", () => {
  it("creates a group from a name alone and opens it", async () => {
    const calls = serve({ "GET /admin/groups": [], "POST /admin/groups": { ...G1, id: "g9" } });
    const user = show("/admin/group");
    await screen.findByText(/還沒有群組/);
    await user.click(screen.getByRole("button", { name: "新增群組" }));
    await user.type(screen.getByLabelText("名稱"), "暑期研習");
    await user.click(screen.getByRole("button", { name: "建立" }));
    await waitFor(() => expect(calls.some((c) => c.path === "/admin/groups/g9")).toBe(true));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ name: "暑期研習" });
  });

  const detail = {
    ...G1,
    models: [{ slug: "azure/x", display_name: "模型 X", effect: "allowed" }],
    members: [
      { id: "m1", email: "a@x", display_name: "A", source: "rule" },
      { id: "m2", email: "b@x", display_name: "B", source: "manual" },
    ],
  };
  const impact = {
    people: [
      { member_id: "m1", email: "a@x", display_name: "A", gains: [], loses: ["azure/x"] },
      { member_id: "m2", email: "b@x", display_name: "B", gains: [], loses: ["azure/x"] },
    ],
  };

  it("shows who loses which model before deleting, and only then deletes", async () => {
    const calls = serve({ "GET /admin/groups/g1": detail, "GET /admin/groups/g1/impact": impact });
    const user = show("/admin/group/g1");
    expect(await screen.findByText("規則加入")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "刪除" }));
    const box = await screen.findByRole("alertdialog");
    expect(await within(box).findByText(/2 個人能用的模型會改變/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await user.click(within(box).getByRole("button", { name: "刪除" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.path === "/admin/groups/g1")).toBe(true));
  });

  it("letting people open groups starts from a default the admin can change", async () => {
    const calls = serve({
      "GET /admin/groups/g1": { ...detail, total_usd: null, share_usd: null, open_max_usd: null, open_max_count: null },
    });
    const user = show("/admin/group/g1");
    await user.click(await screen.findByRole("button", { name: "編輯" }));
    await user.click(screen.getByText("讓成員自行開設群組"));
    await user.click(screen.getByRole("button", { name: /使用預設值/ }));
    expect(screen.getByLabelText(/每個群組最多/)).toHaveValue("30");
    expect(screen.queryByRole("button", { name: /使用預設值/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "儲存" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")?.body).toMatchObject({ open_max_usd: 30, open_max_count: 1 });
  });

  it("removing one person shows the effect on that person only", async () => {
    const calls = serve({ "GET /admin/groups/g1": detail, "GET /admin/groups/g1/impact": impact });
    const user = show("/admin/group/g1");
    await user.click(await screen.findByRole("button", { name: "移出 A（a@x）" }));
    const box = await screen.findByRole("alertdialog");
    expect(await within(box).findByText(/1 個人能用的模型會改變/)).toBeInTheDocument();
    await user.click(within(box).getByRole("button", { name: "移出" }));
    await waitFor(() => expect(calls.at(-1)).toBeDefined());
    expect(calls.some((c) => c.method === "DELETE" && c.path === "/admin/groups/g1/members/m1")).toBe(true);
  });
});

describe("join rules", () => {
  const preview = {
    matched: 3, joining: 1, already_in: 1, taken_out: 1,
    members: [{ id: "m1", email: "s1@x", display_name: "S" }],
  };

  it("says in words what a rule does", () => {
    expect(describeConditions({ everyone: true })).toBe("所有人");
    expect(describeConditions({ signin: "google", name_starts: "s" })).toBe("用 Google 登入，而且帳號開頭是 s");
    expect(describeConditions(RULE.conditions)).toBe("email 結尾是 .edu，而且帳號符合樣式 s\\d+");
  });

  it("cannot be saved before the preview; saving applies it only when asked to", async () => {
    const calls = serve({
      "GET /admin/groups": [G1], "GET /admin/join-rules": [],
      "POST /admin/join-rules/preview": preview, "POST /admin/join-rules": { ...RULE, id: "r9" },
    });
    const user = show("/admin/group/rules");
    await user.click(await screen.findByRole("button", { name: "新增規則" }));
    await user.type(screen.getByLabelText("規則名稱"), "學生");
    await user.type(screen.getByLabelText("帳號（@ 前面）"), "s");
    expect(screen.getByRole("button", { name: "儲存" })).toBeDisabled();
    await user.click(await screen.findByRole("button", { name: "甲組" }));
    expect(await screen.findByText(/有 3 人符合，1 人已經在群組，1 人曾被手動移出/)).toBeInTheDocument();
    expect(screen.getByText("S（s1@x）")).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: /立刻讓這 1 人加入/ }));
    await user.click(screen.getByRole("button", { name: "儲存" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    const saved = calls.find((c) => c.method === "POST" && c.path === "/admin/join-rules");
    expect(saved?.body).toEqual({ name: "學生", conditions: { name_starts: "s" }, group_ids: ["g1"] });
    expect(calls.some((c) => c.path.endsWith("/apply"))).toBe(false);
  });

  it("editing keeps a condition the form has no field for", async () => {
    const calls = serve({
      "GET /admin/groups": [G1], "GET /admin/join-rules": [RULE],
      "POST /admin/join-rules/preview": { ...preview, joining: 0, members: [] },
      "PATCH /admin/join-rules/r1": RULE,
    });
    const user = show("/admin/group/rules");
    await user.click(await screen.findByRole("button", { name: "編輯" }));
    const text = screen.getByLabelText("帳號（@ 前面）");
    expect(text).toHaveValue("s\\d+");
    await user.clear(text);
    await user.type(text, "t");
    await waitFor(() => expect(screen.getByRole("button", { name: "儲存" })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: "儲存" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({
      name: "學號", conditions: { email_suffix: ".edu", name_pattern: "t" }, group_ids: ["g1"],
    });
  });
});

describe("help from a model", () => {
  const G2 = { ...base, id: "g2", name: "乙組", member_count: 0 };
  const writer = { "GET /admin/groups": [G1, G2], "GET /admin/join-rules": [], "GET /admin/join-rules/writer": { model: "Day" } };

  it("a description becomes drafts and questions; saving still goes through the preview", async () => {
    const calls = serve({
      ...writer,
      "POST /admin/join-rules/draft": {
        rules: [{ name: "學員", conditions: { name_pattern: "^(?:s\\d+)$" }, group_ids: ["g1"] }],
        questions: ["工作人員用哪個網域？"],
      },
      "POST /admin/join-rules/preview": { matched: 1, joining: 0, already_in: 1, taken_out: 0, members: [] },
      "POST /admin/join-rules": RULE,
    });
    const user = show("/admin/group/rules");
    await user.type(await screen.findByLabelText("描述規則"), "s 加數字是學員");
    await user.click(screen.getByRole("button", { name: "產生規則" }));
    expect(await screen.findByText("工作人員用哪個網域？")).toBeInTheDocument();
    expect(screen.getByText("帳號符合樣式 s\\d+")).toBeInTheDocument();
    expect(calls.some((c) => c.path === "/admin/join-rules" && c.method === "POST")).toBe(false);
    await user.click(screen.getByRole("button", { name: "看影響誰，再儲存" }));
    expect(await screen.findByText(/有 1 人符合/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "儲存" }));
    await waitFor(() => expect(calls.find((c) => c.path === "/admin/join-rules" && c.method === "POST")?.body).toEqual({
      name: "學員", conditions: { name_pattern: "s\\d+" }, group_ids: ["g1"], description: "s 加數字是學員",
    }));
  });

  it("without a default model it says what to set, and typing rules still works", async () => {
    serve({ ...writer, "GET /admin/join-rules/writer": { model: null } });
    show("/admin/group/rules");
    expect(await screen.findByText(/要先到「模型」設定/)).toBeInTheDocument();
    expect(screen.queryByLabelText("描述規則")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "新增規則" })).toBeEnabled();
  });

  it("a roster is sent only after consent, and joins only what stays ticked", async () => {
    const calls = serve({
      ...writer,
      "POST /admin/groups/suggest": {
        groups: [
          { group_id: "g1", name: "甲組", members: [{ id: "m1", email: "amy" }] },
          { group_id: "g2", name: "乙組", members: [{ id: "m2", email: "bob" }] },
        ],
        unplaced: [], unknown: ["zoe 甲"], questions: [],
      },
    });
    const user = show("/admin/group");
    await user.click(await screen.findByRole("button", { name: "用名冊分組" }));
    await user.type(await screen.findByLabelText("名冊"), "amy 甲");
    const go = screen.getByRole("button", { name: "建議分組" });
    expect(go).toBeDisabled();
    await user.click(screen.getByRole("checkbox", { name: /送給 Day 處理/ }));
    await user.click(go);
    expect(await screen.findByText("zoe 甲")).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: /乙組/ }));
    await user.click(screen.getByRole("button", { name: "加入這些群組" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    const joined = calls.filter((c) => c.path.endsWith("/members"));
    expect(joined.map((c) => [c.path, c.body])).toEqual([["/admin/groups/g1/members", { member_ids: ["m1"] }]]);
  });
});
