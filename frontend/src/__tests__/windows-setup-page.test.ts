/// <reference types="node" />
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

// @ts-expect-error jsdom comes with vitest here; its types are not installed
import { JSDOM } from "jsdom";
import { afterEach, describe, expect, it, vi } from "vitest";

// The window of the Windows Codex helper (specs 067, 068). It has no build step
// of its own, so its behaviour is checked here.
const html = readFileSync(resolve(process.cwd(), "../clients/windows-setup/page.html"), "utf8");
const usage = {
  name: "王小明", computer: "own", expires_at: null, percent: 85, headline: "本月已用 85%",
  detail: "1 月 1 日重新計算。", slowed: false, models: [{ name: "模型 X", percent: 100 }],
};
const base = {
  version: 15,
  step: "ready", message: "", running: false, account: "platform", own_saved: true, usage, usage_error: "",
  usage_at: Date.now() / 1000, own_use: null, installed: false, autostart: false, newer: "", cleanup: null, stages: null, stage: 0,
  codex: { installed: "26.1.0.0", latest: "26.1.0.0", behind: false, pack: null, done: 0, total: 0 },
};
type State = Record<string, unknown>;
type Sent = { action: string } & Record<string, unknown>;
let dom: { window: Window } | undefined;

function open(state: State, answer: (s: Sent) => State = () => ({})) {
  const sent: Sent[] = [];
  let now: State = { ...base, ...state };
  dom = new JSDOM(html, {
    url: "http://127.0.0.1:5000/pass/",
    runScripts: "dangerously",
    beforeParse(w: Window) {
      w.fetch = (async (path: string, init?: { body: string }) => {
        if (init) {
          sent.push({ action: path, ...JSON.parse(init.body) });
          now = { ...now, ...answer(sent.at(-1)!) };
        }
        return { json: async () => now };
      }) as unknown as typeof w.fetch;
    },
  });
  const doc = dom!.window.document;
  const seen = () => [...doc.body.children].filter((e) => !(e as HTMLElement).hidden && e.tagName !== "SCRIPT");
  const text = () => seen().map((e) => e.textContent).join(" ");
  const labels = () => seen().flatMap((e) => [...e.querySelectorAll("button")]).map((b) => b.textContent);
  const press = (label: string) => [...doc.querySelectorAll("button")].find((b) => b.textContent === label)!.click();
  const ready = (what: string) => vi.waitFor(() => expect(text()).toContain(what));
  return { doc, text, labels, press, sent, ready };
}

afterEach(() => dom?.window.close());

describe("Codex helper window", () => {
  const inUse = (page: ReturnType<typeof open>) => page.doc.querySelector(".accounts [aria-pressed=true]")!.textContent;

  it("switches with one press, and says first that Codex will be closed", async () => {
    const page = open({ running: true }, () => ({ step: "done", account: "own", running: false, message: "已切換。" }));
    await page.ready("使用中・王小明");
    expect(inUse(page)).toContain("本平台");
    expect(page.text()).toContain("進行中的工作會中斷");
    page.press("自己的帳號切換（會關閉 Codex）");
    await page.ready("✓ 已切換。");
    expect(inUse(page)).toContain("自己的帳號");
    expect(page.sent).toEqual([{ action: "switch", to: "own", close: true }]);
    expect(page.labels()).toContain("本平台切換");
    expect(page.text()).toContain("自己帳號的用量");
    page.doc.querySelector<HTMLButtonElement>(".accounts [aria-pressed=true]")!.click(); // already there
    expect(page.sent).toHaveLength(1);
  });

  it("puts opening Codex first, and keeps what is seldom needed folded", async () => {
    const page = open({ installed: true });
    await page.ready("本月已用");
    expect([...page.doc.querySelectorAll("button.go")].map((b) => b.textContent)).toEqual(["打開 Codex"]);
    expect(page.doc.querySelector<HTMLDetailsElement>("#more details")!.open).toBe(false);
    expect(page.doc.querySelectorAll(".note")).toHaveLength(0);
    page.press("打開 Codex");
    await vi.waitFor(() => expect(page.sent).toEqual([{ action: "codex" }]));
  });

  it("can fill the plugin store again, on the platform's account only", async () => {
    const page = open({ running: true }, () => ({ step: "plugins" }));
    await page.ready("使用中・王小明");
    page.press("關閉 Codex 並重新整理外掛商店");
    await vi.waitFor(() => expect(page.sent).toEqual([{ action: "store", close: true }]));
    await page.ready("正在準備外掛清單…");
    dom!.window.close();
    const own = open({ account: "own" });
    await own.ready("自己的帳號");
    expect(own.labels().join()).not.toContain("外掛商店");
  });

  it("lets the person go on when Windows does not say that it is done", async () => {
    const page = open({ account: "none", usage: null, step: "installing" }, () => ({ step: "done", message: "" }));
    await page.ready("正在安裝 Codex…");
    expect(page.labels()).not.toContain("Codex 已經裝好，繼續");
    const w = dom!.window as unknown as { Date: DateConstructor };
    const real = w.Date.now;
    w.Date.now = () => real() + 60_000;
    await vi.waitFor(() => expect(page.labels()).toContain("Codex 已經裝好，繼續"), { timeout: 4000 });
    page.press("Codex 已經裝好，繼續");
    await page.ready("要用哪個帳號開始？");
    expect(page.sent).toEqual([{ action: "go-ahead" }]);
  });

  it("asks a first-time user only to sign in", async () => {
    const page = open({ account: "none", usage: null }, (s) =>
      s.action === "setup" ? { step: "waiting", code: "ABCD-EFGH", link: "https://x.example/device" } : {},
    );
    await page.ready("要用哪個帳號開始？");
    expect(page.text()).not.toContain("本平台用量");
    page.press("本平台登入後就能使用");
    await page.ready("ABCD-EFGH");
    page.press("登入並確認");
    await vi.waitFor(() => expect(page.sent.at(-1)).toEqual({ action: "login" }));
  });

  it("says why it failed, as text, and repeats the same change", async () => {
    const page = open({ account: "own" }, () => ({ step: "failed", message: "連不上 <b>平台</b>" }));
    await page.ready("自己的帳號");
    page.press("本平台切換");
    await page.ready("連不上 <b>平台</b>");
    page.press("再試一次");
    await vi.waitFor(() => expect(page.sent).toHaveLength(2));
    expect(page.sent[1]).toEqual({ action: "switch", to: "platform", close: true });
  });

  it("shows the use, and what to do when it cannot", async () => {
    const page = open({});
    await page.ready("本月已用 85%");
    expect(page.doc.querySelector<HTMLElement>(".bar > .high")!.style.width).toBe("85%");
    dom!.window.close();
    const out = open({ usage: null, usage_error: "signed_out" });
    await out.ready("登入已經結束");
    out.press("重新登入");
    await vi.waitFor(() => expect(out.sent[0]).toEqual({ action: "setup", close: true }));
  });

  it("adds shortcuts, waits in the corner only if asked, and offers a newer program", async () => {
    const page = open({ newer: "https://x.example/new.exe" }, (s) =>
      s.action === "install" ? { installed: true } : s.action === "autostart" ? { autostart: s.on } : {},
    );
    await page.ready("有新版");
    page.press("加上捷徑");
    await page.ready("解除安裝小幫手…");
    expect(page.text()).not.toContain("加上捷徑");
    page.doc.querySelector<HTMLInputElement>("input[type=checkbox]")!.click();
    await vi.waitFor(() => expect(page.sent.at(-1)).toEqual({ action: "autostart", on: true }));
    expect(page.sent[0]).toEqual({ action: "install" });
  });

  it("does not offer to wait in the corner of a shared computer", async () => {
    const page = open({ usage: { ...usage, computer: "public", expires_at: "2026-12-30T10:00:00Z" } });
    await page.ready("這是公用電腦");
    expect(page.doc.querySelector("input[type=checkbox]")).toBeNull();
    expect(page.text()).toContain("自動登出");
  });

  it("installs Codex first where there is none, from the file next to it", async () => {
    const none = { ...base.codex, installed: "", pack: { version: "26.1.0.0", problem: "" } };
    const page = open({ account: "none", usage: null, codex: none }, () => ({ step: "installing" }));
    await page.ready("先安裝 Codex");
    expect(page.text()).toContain("不必下載");
    expect(page.labels()[0]).toBe("安裝 Codex");
    expect(page.doc.querySelectorAll("button.go")).toHaveLength(1);
    page.press("安裝 Codex");
    await page.ready("正在安裝 Codex");
    expect(page.sent).toEqual([{ action: "get-codex", close: true }]);
    expect(page.labels()).not.toContain("安裝 Codex");
  });

  it("says why a file next to it cannot be used, shows progress and can stop", async () => {
    const none = { ...base.codex, installed: "", pack: { version: "", problem: "這不是 OpenAI 的 <i>Codex</i>" } };
    const page = open({ account: "none", usage: null, codex: none }, (s) =>
      s.action === "stop" ? { step: "ready" } : { step: "downloading", codex: { ...none, done: 425e6, total: 850e6 } },
    );
    await page.ready("這不是 OpenAI 的 <i>Codex</i>");
    page.press("安裝 Codex");
    await page.ready("425 / 850 MB");
    page.press("停止");
    await page.ready("先安裝 Codex");
  });

  it("offers an update that closes Codex", async () => {
    const page = open({ running: true, codex: { ...base.codex, latest: "26.2.0.0", behind: true } });
    await page.ready("Codex 有新版（26.2.0.0）");
    page.press("關閉 Codex 並更新");
    await vi.waitFor(() => expect(page.sent).toEqual([{ action: "get-codex", close: true }]));
  });

  it("asks whether to update an old Codex; Enter says yes", async () => {
    const old = { ...base.codex, installed: "25.1.0.0", pack: { version: "26.1.0.0", problem: "" } };
    const page = open({ step: "ask_update", running: true, account: "none", usage: null, codex: old }, () => ({ step: "installing" }));
    await page.ready("要更新 Codex 嗎？");
    expect(page.text()).toContain("25.1.0.0");
    expect(page.doc.activeElement?.textContent).toBe("關閉 Codex 並更新（建議）");
    (page.doc.activeElement as HTMLButtonElement).click();
    await page.ready("正在安裝 Codex");
    expect(page.sent).toEqual([{ action: "continue", on: true, close: true }]);

    dom!.window.close();
    const no = open({ step: "ask_update", codex: old }, () => ({ step: "ready" }));
    await no.ready("要更新 Codex 嗎？");
    no.press("先不要");
    await vi.waitFor(() => expect(no.sent).toEqual([{ action: "continue", on: false }]));
  });

  it("offers to delete the installer, ticked, only while it is at work", async () => {
    const box = (page: ReturnType<typeof open>) => page.doc.querySelector<HTMLInputElement>("#now input[type=checkbox]");
    const page = open({ step: "installing", cleanup: true }, (s) => ({ cleanup: s.on }));
    await page.ready("完成後刪除下載的安裝檔");
    expect(box(page)!.checked).toBe(true);
    const before = box(page)!;
    before.click();
    await vi.waitFor(() => expect(page.sent).toEqual([{ action: "cleanup", on: false }]));
    await vi.waitFor(() => expect(box(page)).not.toBe(before)); // drawn from the answer
    expect(box(page)!.checked).toBe(false);

    dom!.window.close();
    const usual = open({});
    await usual.ready("本平台");
    expect(box(usual)).toBeNull();
  });

  it("uninstalls after asking, and leaves Codex alone unless told", async () => {
    const page = open({ installed: true, running: true }, (s) =>
      s.action === "ask-uninstall" ? { step: "ask_remove" } : s.action === "keep" ? { step: "ready" } : { step: "removed", message: "這台電腦已登出本平台。" },
    );
    await page.ready("本月已用");
    page.press("解除安裝小幫手…");
    await page.ready("要解除安裝 Codex 小幫手嗎？");
    page.press("取消");
    await page.ready("本月已用");
    page.press("解除安裝小幫手…");
    await page.ready("可以繼續用");
    expect(page.labels()).toContain("解除安裝"); // nothing is closed
    page.doc.querySelector<HTMLInputElement>("#now input")!.click();
    expect(page.doc.querySelector<HTMLInputElement>("#now input")!.checked).toBe(true);
    page.press("關閉 Codex 並解除安裝");
    await page.ready("已經解除安裝");
    expect(page.sent.at(-1)).toEqual({ action: "uninstall", on: true });
    expect(page.text()).toContain("已登出本平台");
    expect(page.labels()).toEqual([]);
  });

  it("signs a shared computer out unless told otherwise", async () => {
    const page = open({ step: "ask_remove", usage: { ...usage, computer: "public" } });
    await page.ready("要解除安裝");
    expect(page.doc.querySelector<HTMLInputElement>("#now input")!.checked).toBe(true);
  });

  it("lets a newcomer begin with the own account", async () => {
    const page = open({ account: "none", usage: null }, () => ({ step: "own_login" }));
    await page.ready("要用哪個帳號開始？");
    expect(page.labels()[0]).toContain("建議先用");
    page.press("自己的 ChatGPT 帳號建議先用：快用完時會提醒你換");
    await page.ready("請在 Codex 登入");
    expect(page.sent).toEqual([{ action: "own" }]);
    expect(page.labels()).toContain("改用本平台");
  });

  it("can tell someone who has only the own account, too", async () => {
    const page = open({ account: "own", usage: null }, (s) => ({ autostart: s.on }));
    await page.ready("用量快滿時通知我");
    page.doc.querySelector<HTMLInputElement>("#own input")!.click();
    await vi.waitFor(() => expect(page.sent).toEqual([{ action: "autostart", on: true }]));
    await vi.waitFor(() => expect(page.doc.querySelector<HTMLInputElement>("#own input")!.checked).toBe(true));
  });

  it("offers the platform when the own account runs out, and the way back later", async () => {
    const page = open({ account: "own", running: true, own_use: { percent: 94, resets: Date.now() / 1000 + 3600, back: false } }, () => ({ step: "done", message: "已切換。", account: "platform" }));
    await page.ready("額度快用完了");
    expect(page.text()).toContain("已用 94%");
    page.press("關閉 Codex 並換到本平台");
    await vi.waitFor(() => expect(page.sent).toEqual([{ action: "switch", to: "platform", close: true }]));
    await page.ready("✓ 已切換。");

    dom!.window.close();
    const back = open({ own_use: { percent: 0, resets: 0, back: true } }, () => ({ step: "done", message: "已切換。" }));
    await back.ready("自己的帳號額度恢復了");
    back.press("換回自己的帳號");
    await vi.waitFor(() => expect(back.sent).toEqual([{ action: "switch", to: "own", close: true }]));
    await back.ready("✓ 已切換。");
  });

  it("shows how far it is: real numbers where there are any, else that it is alive", async () => {
    const stages = ["取得安裝檔", "檢查", "安裝", "登入"];
    const page = open({ step: "unpacking", stages, stage: 0, codex: { ...base.codex, done: 427e6, total: 855e6 } });
    await page.ready("49%（427 / 855 MB）");
    expect(page.doc.getElementById("fill")!.style.width).toBe("49%");
    expect(page.doc.getElementById("account")!.hidden).toBe(true); // nothing else to press meanwhile

    dom!.window.close();
    const busy = open({ step: "installing", stages, stage: 2 });
    await busy.ready("已經 0 秒");
    expect(busy.doc.querySelector(".bar .moving")).not.toBeNull();
    expect(busy.doc.querySelector("[aria-current]")!.textContent).toBe("3 安裝");
    expect(busy.text()).toContain("✓ 檢查");
    expect(busy.text()).not.toMatch(/\d%（/);
  });
});
