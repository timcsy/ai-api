import { useQuery } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useToast } from "@/components/ui/use-toast";
import { type ApiError, api } from "@/lib/api-client";
import { copyToClipboard } from "@/lib/clipboard";

type Os = "unix" | "windows";

function defaultOs(): Os {
  if (typeof navigator !== "undefined" && /win/i.test(navigator.userAgent)) return "windows";
  return "unix";
}

type SetupProgram =
  | { available: false }
  | {
      available: true;
      url: string;
      sha256: string;
      size: number;
      codex: string;
      full: { url: string; codex: string; size: number; sha256: string } | null;
    };

const mb = (bytes: number) => `約 ${Math.ceil(bytes / 1_000_000)} MB`;

function Download(props: { title: string; size: string; href: string; main?: boolean; children: React.ReactNode }) {
  return (
    <li className="flex items-center gap-4 p-4">
      <div className="min-w-0 flex-1">
        <p className="font-medium">{props.title}</p>
        <p className="text-sm text-muted-foreground">{props.children}</p>
        <p className="mt-0.5 text-xs text-muted-foreground">{props.size}</p>
      </div>
      <Button asChild size="sm" variant={props.main ? "default" : "outline"} className="shrink-0">
        <a href={props.href} download aria-label={props.title.startsWith("打包") ? props.title : `下載 ${props.title}`}>
          下載
        </a>
      </Button>
    </li>
  );
}

/** Everything that is not needed to get going stays closed. */
function More({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <details className="group py-3 text-sm">
      <summary className="flex cursor-pointer select-none list-none items-center justify-between gap-2 [&::-webkit-details-marker]:hidden">
        {title}
        <ChevronDown aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180" />
      </summary>
      <div className="space-y-2 pt-3 text-muted-foreground">{children}</div>
    </details>
  );
}

function Step({ children }: { children: React.ReactNode }) {
  return <p className="pt-2 font-medium text-foreground first:pt-0">{children}</p>;
}

function Command({ text, copied }: { text: string; copied: string }) {
  const { toast } = useToast();
  return (
    <div className="flex items-start gap-2">
      <code className="min-w-0 flex-1 break-all rounded bg-muted px-2 py-1.5 text-sm text-foreground">{text}</code>
      <Button
        variant="outline"
        size="sm"
        onClick={async () => {
          await copyToClipboard(text);
          toast({ title: copied });
        }}
      >
        複製
      </Button>
    </div>
  );
}

/**
 * Installing Codex: on Windows a program to double-click (spec 067, 069), elsewhere
 * one command. `children` goes with the advanced things, `baseUrl` the gateway's address.
 */
export function CodexInstallCard({ baseUrl, children }: { baseUrl: string; children?: React.ReactNode }) {
  const [os, setOs] = React.useState<Os>(defaultOs);
  const found = useQuery<SetupProgram, ApiError>({
    queryKey: ["install", "windows"],
    queryFn: () => api<SetupProgram>("/install/windows"),
    staleTime: Infinity,
  });
  const windows = os === "windows";
  const program = windows && found.data?.available ? found.data : null;
  const base = baseUrl.replace(/\/$/, "");
  const run = (name: string) =>
    windows ? `irm ${base}/install/${name}.ps1 | iex` : `curl -fsSL ${base}/install/${name}.sh | sh`;

  const command = (
    <>
      <Command text={run("codex")} copied="已複製安裝指令" />
      {windows && (
        <p>
          在「開始」搜尋「PowerShell」，貼上後按 Enter。不要用「命令提示字元」，它不認得這個指令。
        </p>
      )}
      <p>執行前請先完全關閉 Codex（包含工作列的圖示），否則設定會被蓋掉。</p>
    </>
  );

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-3 space-y-0 pb-4">
        <CardTitle className="text-lg">安裝 Codex</CardTitle>
        <div className="inline-flex rounded-md border p-0.5 text-sm">
          {(["windows", "unix"] as const).map((o) => (
            <button
              key={o}
              type="button"
              aria-pressed={os === o}
              onClick={() => setOs(o)}
              className={`rounded px-3 py-1 ${os === o ? "bg-primary text-primary-foreground" : "text-muted-foreground"}`}
            >
              {o === "windows" ? "Windows" : "macOS / Linux"}
            </button>
          ))}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {program ? (
          <>
            <ul className="divide-y rounded-md border">
              <Download title="Codex 小幫手" size={mb(program.size)} href={program.url} main>
                自己的電腦用這個。點兩下就會幫你裝好 Codex 並登入。
              </Download>
              <Download title="Codex 安裝檔" size="約 860 MB，從 OpenAI 官方下載" href={program.codex}>
                和小幫手放在同一個資料夾，就不必再下載一次。
              </Download>
              {program.full && (
                <Download title="打包下載" size={`${mb(program.full.size)}，Codex ${program.full.codex}`} href={program.full.url}>
                  以上兩個檔案的壓縮檔，適合要裝很多台電腦時用。
                </Download>
              )}
            </ul>
            <div className="rounded-md border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
              <p className="font-medium">打開小幫手時，如果出現「Windows 已保護您的電腦」</p>
              <ol className="mt-1 list-decimal space-y-0.5 pl-5">
                <li>
                  按文字下方的<strong>「其他資訊」</strong>
                </li>
                <li>
                  再按右下角出現的<strong>「仍要執行」</strong>
                </li>
              </ol>
              <p className="mt-2 text-xs">
                小幫手還沒有數位簽章，所以 Windows 會提醒。請只對從本平台下載的小幫手這樣做。瀏覽器說這個檔案不常下載時，選「保留」。
              </p>
            </div>
          </>
        ) : (
          <div className="space-y-2 text-sm text-muted-foreground">
            {!windows && <p>打開「終端機」，貼上這行指令，再到瀏覽器按一次授權就完成。</p>}
            {command}
          </div>
        )}

        <p className="text-sm text-muted-foreground">
          已經裝過 Codex 也可以直接安裝，原本的設定會先備份。編輯器（VS Code、Cursor、JetBrains）裡的 Codex 會一起切換，網頁版不適用。
        </p>

        <div className="divide-y border-t">
          {program && (
            <More title="要裝很多台電腦">
              <ol className="list-decimal space-y-1 pl-5">
                <li>下載「打包下載」並解壓縮，會得到 codex-helper 和 ChatGPT-x64 兩個檔案。</li>
                <li>把兩個檔案一起傳到每台電腦的同一個資料夾，例如「下載」。</li>
                <li>都傳完後，點兩下 codex-helper，出現警告時照上面的步驟繼續。Windows 詢問時按「是」，再選擇帳號。</li>
              </ol>
              <p>安裝需要系統管理員權限。裝好後預設會刪除這兩個檔案，安裝時可以取消勾選。</p>
              <p>
                廣播軟體能以系統管理員執行程式時，執行小幫手並加上 <code>--install-codex</code>，就不必每台按「是」。
              </p>
            </More>
          )}
          <More title={program ? "小幫手不能用？改用指令" : "其他指令"}>
            {program && (
              <>
                <Step>1. 電腦還沒有 Codex：先安裝</Step>
                <Command text={run("codex-app")} copied="已複製安裝指令" />
                <p>
                  在「開始」搜尋「PowerShell」，按右鍵選「以系統管理員身分執行」再貼上。「下載」資料夾裡已經有 Codex 安裝檔時會直接使用。
                </p>
                <Step>2. 連線到本平台</Step>
                {command}
              </>
            )}
            <Step>換回原本的設定</Step>
            <Command text={run("codex-restore")} copied="已複製還原指令" />
            <p>安裝前的設定和登入都有備份，這會把它們放回來。執行前也要先完全關閉 Codex。</p>
            <Step>安裝指令列版（CLI）</Step>
            <Command
              text={windows ? `$env:CODEX_WITH_CLI='1'; ${run("codex")}` : `${run("codex")} -s -- --cli`}
              copied="已複製安裝指令"
            />
            <p>多數人不需要。這會先備份，再把 Codex 重設為乾淨的平台設定，並取代目前的登入。</p>
          </More>
          {(children || program) && (
            <More title="進階">
              {children}
              {program && (
                <>
                  <Step>確認檔案沒有被換過</Step>
                  <p>
                    在 PowerShell 執行 <code>Get-FileHash 檔案路徑</code>，結果應該等於（不分大小寫）：
                  </p>
                  <code className="block break-all text-xs">小幫手：{program.sha256}</code>
                  {program.full && <code className="block break-all text-xs">壓縮檔：{program.full.sha256}</code>}
                </>
              )}
            </More>
          )}
        </div>
        <a
          href="https://developers.openai.com/codex"
          target="_blank"
          rel="noreferrer"
          className="inline-block text-sm text-muted-foreground underline underline-offset-4 hover:text-foreground"
        >
          Codex 官方說明
        </a>
      </CardContent>
    </Card>
  );
}
