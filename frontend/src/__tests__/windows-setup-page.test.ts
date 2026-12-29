/// <reference types="node" />
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

// @ts-expect-error jsdom comes with vitest here; its types are not installed
import { JSDOM } from "jsdom";
import { afterEach, describe, expect, it, vi } from "vitest";

// The page inside the Windows setup program (spec 067). It has no build step of
// its own, so its behaviour is checked here.
const html = readFileSync(resolve(process.cwd(), "../clients/windows-setup/page.html"), "utf8");
const base = { message: "", running: false, can_restore: false };
type Sent = { action: string; force: boolean };
let dom: { window: Window } | undefined;

function open(states: Record<string, unknown>[], answer: (s: Sent) => Record<string, unknown> = () => ({})) {
  const sent: Sent[] = [];
  let now = { ...base, ...states[0] };
  dom = new JSDOM(html, {
    url: "http://127.0.0.1:5000/pass/",
    runScripts: "dangerously",
    beforeParse(w: Window) {
      w.fetch = (async (path: string, init?: { body: string }) => {
        if (init) {
          sent.push({ action: path, ...JSON.parse(init.body) });
          now = { ...base, ...answer(sent.at(-1)!) };
        }
        return { json: async () => now };
      }) as unknown as typeof w.fetch;
    },
  });
  const doc = dom!.window.document;
  const text = () => doc.querySelector("main")!.textContent!;
  const press = (label: string) =>
    [...doc.querySelectorAll("button")].find((b) => b.textContent === label)!.click();
  return { doc, text, press, sent };
}

afterEach(() => dom?.window.close());

describe("Windows setup page", () => {
  it("starts, asks to close Codex, and carries on only when told to", async () => {
    const page = open([{ step: "ready" }], (s) =>
      s.force ? { step: "waiting", code: "ABCD-EFGH", link: "https://x.example/device?code=ABCD-EFGH" } : { step: "close_codex" },
    );
    await vi.waitFor(() => expect(page.text()).toContain("設定 Codex"));
    expect(page.text()).not.toContain("還原成原本的設定");
    page.press("開始設定");
    await vi.waitFor(() => expect(page.text()).toContain("請先關閉 Codex"));
    page.press("不關閉，仍要繼續");
    await vi.waitFor(() => expect(page.text()).toContain("ABCD-EFGH"));
    expect(page.sent).toEqual([{ action: "start", force: false }, { action: "start", force: true }]);
    const link = page.doc.querySelector<HTMLAnchorElement>("a.go")!;
    expect([link.href, link.target]).toEqual(["https://x.example/device?code=ABCD-EFGH", "_blank"]);
  });

  it("says why it failed, as text, and repeats the same action", async () => {
    const page = open([{ step: "ready", can_restore: true }], () => ({ step: "failed", message: "連不上 <b>平台</b>" }));
    await vi.waitFor(() => expect(page.text()).toContain("還原成原本的設定"));
    page.press("還原成原本的設定");
    await vi.waitFor(() => expect(page.text()).toContain("連不上 <b>平台</b>"));
    page.press("再試一次");
    await vi.waitFor(() => expect(page.sent.map((s) => s.action)).toEqual(["restore", "restore"]));
  });

  it.each([["done", "完成，可以開啟 Codex 了"], ["restored", "已還原成原本的設定"], ["checking", "正在設定"]])(
    "shows %s", async (step, title) => {
      const page = open([{ step }]);
      await vi.waitFor(() => expect(page.text()).toContain(title));
    },
  );
});
