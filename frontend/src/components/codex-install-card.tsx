import { useQuery } from "@tanstack/react-query";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useToast } from "@/components/ui/use-toast";
import { type ApiError, api } from "@/lib/api-client";
import { copyToClipboard } from "@/lib/clipboard";

type Os = "unix" | "windows";

function defaultOs(): Os {
  if (typeof navigator !== "undefined" && /win/i.test(navigator.userAgent)) return "windows";
  return "unix";
}

type SetupProgram = { available: false } | { available: true; url: string; sha256: string; size: number; codex: string; full: { url: string; codex: string; size: number; sha256: string } | null };

function Choice(props: { title: string; label: string; href: string; main?: boolean; children: React.ReactNode }) {
  return (
    <li className="flex flex-col gap-2">
      <p>{props.title}</p>
      <Button asChild size="sm" variant={props.main ? "default" : "outline"} className="h-auto min-h-9 whitespace-normal">
        <a href={props.href} download>
          {props.label}
        </a>
      </Button>
      <p className="text-xs text-muted-foreground">{props.children}</p>
    </li>
  );
}

/** The double-click way (spec 067). Not signed yet, so say what Windows will show. */
function WindowsSetup() {
  const program = useQuery<SetupProgram, ApiError>({
    queryKey: ["install", "windows"],
    queryFn: () => api<SetupProgram>("/install/windows"),
    staleTime: Infinity,
  });
  if (!program.data?.available) return null;
  const { url, sha256, size, codex, full } = program.data;
  const mb = (bytes: number) => `約 ${Math.ceil(bytes / 1_000_000)} MB`;
  return (
    <div className="space-y-2 rounded-md border p-3 text-sm">
      <p className="font-medium">下載後點兩下（不用 PowerShell）</p>
      <ul className="grid gap-3 sm:grid-cols-3">
        <Choice title="小幫手" label={`下載小幫手（${mb(size)}）`} href={url} main>
          自己的電腦用這個就好。沒有 Codex 時會先幫你下載安裝，之後可以切換帳號、看用量，快用完時會通知你。
        </Choice>
        <Choice title="Codex" label="下載 Codex（約 860 MB）" href={codex}>
          OpenAI 官方的安裝檔。和小幫手放在同一個資料夾，再打開小幫手，就不必重新下載。
        </Choice>
        {full && (
          <Choice title="打包下載" label={`下載壓縮檔（${mb(full.size)}）`} href={full.url}>
            上面兩個檔案一次下載（Codex {full.codex}，自動保持最新），適合課程或研習。
          </Choice>
        )}
      </ul>
      <details className="text-xs text-muted-foreground">
        <summary className="cursor-pointer select-none">要裝很多台電腦（課程或研習）</summary>
        <ol className="mt-1 list-decimal space-y-1 pl-5">
          <li>下載壓縮檔並解壓縮，會得到「Codex 小幫手」和「ChatGPT-x64」兩個檔案。</li>
          <li>把兩個檔案一起傳到每台電腦的同一個資料夾，例如「下載」。不要改 ChatGPT-x64 的副檔名。</li>
          <li>兩個檔案都傳完後，再點兩下「Codex 小幫手」。Windows 詢問時按「是」，裝好後選擇帳號。</li>
        </ol>
        <p className="mt-1">
          安裝需要系統管理員權限。裝好後預設會刪除這兩個檔案；要留著的話，請在安裝時取消勾選。
          能用廣播軟體以系統管理員執行時，執行小幫手並在後面加上 <code>--install-codex</code>，每台電腦就不必有人按「是」。
        </p>
      </details>
      <p className="text-xs text-amber-600 dark:text-amber-500">
        這個程式還沒有數位簽章，Windows 可能顯示「Windows 已保護您的電腦」。確認是從本平台下載的，再按「其他資訊」→「仍要執行」。
        如果防毒軟體擋下，或你不放心，請改用下面的一行指令。
      </p>
      <details className="text-xs text-muted-foreground">
        <summary className="cursor-pointer select-none">想確認下載的檔案沒有被換過</summary>
        <p className="mt-1">
          在 PowerShell 執行 <code>Get-FileHash 檔案路徑</code>，結果應該等於（不分大小寫）：
        </p>
        <code className="mt-1 block break-all">小幫手：{sha256}</code>
        {full && <code className="mt-1 block break-all">壓縮檔：{full.sha256}</code>}
      </details>
    </div>
  );
}

/**
 * Phase 19: dashboard "安裝 Codex" card. Shows a single copy-paste install
 * command per OS that points at this platform; the script runs a browser
 * device-flow (no token copy-paste). `baseUrl` is the canonical gateway URL.
 */
export function CodexInstallCard({ baseUrl }: { baseUrl: string }) {
  const { toast } = useToast();
  const [os, setOs] = React.useState<Os>(defaultOs);
  const base = baseUrl.replace(/\/$/, "");
  const command =
    os === "windows"
      ? `irm ${base}/install/codex.ps1 | iex`
      : `curl -fsSL ${base}/install/codex.sh | sh`;
  const restoreCommand =
    os === "windows"
      ? `irm ${base}/install/codex-restore.ps1 | iex`
      : `curl -fsSL ${base}/install/codex-restore.sh | sh`;

  return (
    <Card className="mt-3">
      <CardHeader className="pb-3">
        <CardTitle className="text-base">安裝 Codex</CardTitle>
        <CardDescription>
          在瀏覽器授權一次即可——不需貼 token、不需設環境變數。
          授權後會在你的「我的應用金鑰」新增一把金鑰給這台裝置，並直接寫進 Codex 設定，
          <strong>開啟 Codex 桌面版就能用</strong>。預設<strong>不會安裝指令列（CLI）</strong>
          ——多數人用不到；需要 CLI 的人見下方「進階」。
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-2">
        <div className="inline-flex rounded-md border text-xs">
          <button
            type="button"
            onClick={() => setOs("unix")}
            className={`px-2 py-1 rounded-l-md ${os === "unix" ? "bg-primary text-primary-foreground" : "text-muted-foreground"}`}
          >
            macOS / Linux
          </button>
          <button
            type="button"
            onClick={() => setOs("windows")}
            className={`px-2 py-1 rounded-r-md ${os === "windows" ? "bg-primary text-primary-foreground" : "text-muted-foreground"}`}
          >
            Windows
          </button>
        </div>
        {os === "windows" && <WindowsSetup />}
        {os === "windows" && (
          <p className="text-xs text-amber-600 dark:text-amber-500">
            一行指令請在 <strong>PowerShell</strong> 視窗貼上執行（在「開始」搜尋「PowerShell」開啟）。
            <strong>不要用「命令提示字元 / cmd」</strong>——cmd 不認得 <code>irm</code> 指令會直接報錯。
          </p>
        )}
        <div className="flex items-stretch gap-2">
          <code className="block flex-1 min-w-0 break-all text-sm bg-muted px-2 py-1.5 rounded">
            {command}
          </code>
          <Button
            variant="outline"
            size="sm"
            onClick={async () => {
              await copyToClipboard(command);
              toast({ title: "已複製安裝指令" });
            }}
          >
            複製
          </Button>
        </div>
        <p className="text-xs text-amber-600 dark:text-amber-500">
          ⚠ 若你已安裝 <strong>Codex 桌面版</strong>，請先<strong>完全關閉它</strong>（含 Windows
          工作列／系統匣的常駐圖示）再執行，否則執行中的桌面版會蓋掉這次設定；裝好後再重新開啟。
        </p>
        <details className="text-xs text-muted-foreground">
          <summary className="cursor-pointer select-none">已經裝過 Codex？點此看會發生什麼</summary>
          <div className="mt-2 space-y-2 pl-1">
            <p>
              這個安裝寫進 <code className="break-all">~/.codex</code> 設定 + 一把平台金鑰。讀這份設定的 Codex
              介面都能指向本平台；跑在雲端、綁 ChatGPT 帳號的則不行。
            </p>
            <div>
              <p className="font-medium text-foreground">✓ 適用</p>
              <ul className="mt-1 list-disc space-y-1 pl-5">
                <li>
                  <strong>Codex 桌面 App</strong>（最多人用）：上面的一鍵安裝會直接把平台設定與金鑰寫進
                  <code className="break-all"> ~/.codex</code>（你原本的 config／登入會<strong>先備份成 <code>*.bak-時間戳</code>、可還原</strong>），
                  桌面 App 開起來讀同一份設定就能用、<strong>免再設定、免手動填金鑰</strong>。
                  還沒有桌面 App 時，Windows 可以用上面的 Codex 小幫手安裝，不需要 Microsoft Store。
                </li>
                <li>
                  <strong>編輯器擴充（VS Code / Cursor / JetBrains 的 Codex）</strong>：與桌面版共用同一份
                  <code className="break-all"> ~/.codex</code> 設定，從各自的 marketplace 裝好後通常會一起指向本平台、<strong>免再設定</strong>。
                </li>
                <li>
                  <strong>指令列（CLI，進階選用）</strong>：預設<strong>不會安裝</strong>。需要的人在指令結尾加
                  <code className="break-all"> --cli</code>（Windows 則先設環境變數
                  <code className="break-all"> $env:CODEX_WITH_CLI=&apos;1&apos;</code>）重跑，會另外裝好 CLI 並登入。它會把
                  <code className="break-all"> ~/.codex</code> <strong>重設為乾淨的平台設定</strong>、用平台金鑰取代目前登入；
                  想換回自己的 OpenAI 帳號重跑 <code className="break-all">codex login</code> 或還原備份即可（可逆）。
                </li>
              </ul>
            </div>
            <div>
              <p className="font-medium text-foreground">✗ 不適用</p>
              <ul className="mt-1 list-disc space-y-1 pl-5">
                <li>
                  <strong>網頁版 Codex（chatgpt.com/codex）</strong>：跑在 OpenAI 雲端、綁 ChatGPT 帳號，不經本地設定 → 請用 <strong>CLI</strong>。
                </li>
              </ul>
            </div>
            <div>
              <p className="font-medium text-foreground">想切回原本的 Codex 設定？</p>
              <p className="mt-1">
                安裝前會把你原本的 <code className="break-all">~/.codex</code> 設定備份起來。跑下面這行就能
                <strong>還原回安裝前的設定</strong>（切回你原本的 Codex 帳號／設定）：
              </p>
              <div className="mt-1 flex items-stretch gap-2">
                <code className="block flex-1 min-w-0 break-all bg-muted px-2 py-1 rounded">{restoreCommand}</code>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={async () => {
                    await copyToClipboard(restoreCommand);
                    toast({ title: "已複製還原指令" });
                  }}
                >
                  複製
                </Button>
              </div>
              <p className="mt-1">還原前一樣請先完全關閉 Codex 桌面版（含工作列常駐）。</p>
            </div>
          </div>
        </details>
        <p className="text-xs text-muted-foreground">
          想了解 Codex 怎麼用（指令、功能）？見{" "}
          <a
            href="https://developers.openai.com/codex"
            target="_blank"
            rel="noreferrer"
            className="underline underline-offset-2 hover:text-foreground"
          >
            Codex 官方說明
          </a>
          。（登入／連線本平台請用上面的一行指令，不要在官方頁面用 ChatGPT 帳號重新登入。）
        </p>
      </CardContent>
    </Card>
  );
}
