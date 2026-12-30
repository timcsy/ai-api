import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CodexInstallCard } from "@/components/codex-install-card";

vi.mock("@/lib/clipboard", () => ({ copyToClipboard: vi.fn().mockResolvedValue(undefined) }));
import { copyToClipboard } from "@/lib/clipboard";

function show(program: unknown = { available: false }) {
  vi.spyOn(globalThis, "fetch").mockImplementation(
    async () => new Response(JSON.stringify(program), { headers: { "Content-Type": "application/json" } }),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <CodexInstallCard baseUrl="https://ai.example.com/" />
    </QueryClientProvider>,
  );
}

const PROGRAM = { available: true, url: "/install/codex-setup.exe", sha256: "ab".repeat(32), size: 7_000_000,
  codex: "https://official.example/ChatGPT-x64.msix",
  full: { url: "/install/codex-full.zip", codex: "26.2.0.0", size: 855_300_000, sha256: "cd".repeat(32) } };

describe("<CodexInstallCard />", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("offers Windows a program to double-click, and says what Windows will warn about", async () => {
    const user = userEvent.setup();
    show(PROGRAM);
    await user.click(screen.getByRole("button", { name: "Windows" }));
    expect(await screen.findByRole("link", { name: "下載 Codex 小幫手" })).toHaveAttribute("href", PROGRAM.url);
    expect(screen.getByRole("link", { name: "下載 Codex 安裝檔" })).toHaveAttribute("href", PROGRAM.codex);
    expect(screen.getByRole("link", { name: "打包下載" })).toHaveAttribute("href", PROGRAM.full.url);
    // The rest waits until it is asked for.
    for (const d of document.querySelectorAll("details")) expect(d.open).toBe(false);
    expect(screen.getByText(/codex\.ps1 \| iex/).closest("details")).not.toBeNull();
    expect(screen.getByText(/還沒有數位簽章/)).toBeInTheDocument();
    expect(screen.getByText(`小幫手：${PROGRAM.sha256}`)).toBeInTheDocument();
    // The one-line command stays as the other way.
    expect(screen.getByText(/codex\.ps1 \| iex/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "macOS / Linux" }));
    expect(screen.queryByRole("link", { name: "下載 Codex 小幫手" })).not.toBeInTheDocument();
  });

  it("offers no program where there is none", async () => {
    const user = userEvent.setup();
    show();
    await user.click(screen.getByRole("button", { name: "Windows" }));
    expect(screen.queryByRole("link", { name: "下載 Codex 小幫手" })).not.toBeInTheDocument();
    expect(screen.getByText(/codex\.ps1 \| iex/)).toBeInTheDocument();
  });

  it("shows the per-OS one-line command and copies it", async () => {
    const user = userEvent.setup();
    show();

    // macOS/Linux → curl one-liner.
    await user.click(screen.getByRole("button", { name: "macOS / Linux" }));
    expect(
      screen.getByText("curl -fsSL https://ai.example.com/install/codex.sh | sh"),
    ).toBeInTheDocument();

    // Switch to Windows → PowerShell one-liner.
    await user.click(screen.getByRole("button", { name: "Windows" }));
    expect(
      screen.getByText("irm https://ai.example.com/install/codex.ps1 | iex"),
    ).toBeInTheDocument();

    // Two "複製" buttons now (install + restore-in-details); the install one is first.
    await user.click(screen.getAllByRole("button", { name: "複製" })[0]!);
    expect(copyToClipboard).toHaveBeenCalledWith(
      "irm https://ai.example.com/install/codex.ps1 | iex",
    );
  });

  it("warns Windows users to use PowerShell, not cmd", async () => {
    const user = userEvent.setup();
    show();

    // No PowerShell/cmd warning while on the unix tab.
    await user.click(screen.getByRole("button", { name: "macOS / Linux" }));
    expect(screen.queryByText(/PowerShell/)).not.toBeInTheDocument();

    // Switching to Windows surfaces the "use PowerShell, not cmd" hint.
    await user.click(screen.getByRole("button", { name: "Windows" }));
    expect(screen.getAllByText(/PowerShell/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/命令提示字元/).length).toBeGreaterThan(0);
  });

  it("explains what happens for members who already have Codex installed", async () => {
    const user = userEvent.setup();
    show();
    // The note is collapsed behind a summary; expand it.
    await user.click(screen.getByText(/已經裝過 Codex/));
    // Phase 052: CLI now resets to a clean platform config (prior settings backed up).
    expect(screen.getByText(/重設為乾淨的平台設定/)).toBeInTheDocument();
    // Phase 27: desktop App is now ✓ via shared config (免再設定), not "不建議".
    expect(screen.getByText(/桌面 App 和編輯器/)).toBeInTheDocument();
    expect(screen.getAllByText(/免再設定/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/不建議/)).not.toBeInTheDocument();
  });

  it("links to the official Codex docs", () => {
    show();
    const link = screen.getByRole("link", { name: /Codex 官方說明/ });
    expect(link).toHaveAttribute("href", "https://developers.openai.com/codex");
    expect(link).toHaveAttribute("target", "_blank");
  });
});
