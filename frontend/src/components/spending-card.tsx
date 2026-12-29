import { useQuery } from "@tanstack/react-query";

import { QuotaBar, type Quota } from "@/components/quota-bar";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError, api } from "@/lib/api-client";
import { formatCost } from "@/lib/money";

interface Spending {
  today_usd: number;
  month_usd: number;
  twd_per_usd: number | null;
  quota: Quota;
  has_unpriced: boolean;
  slowed?: boolean;
  alert?: {
    reasons: string[];
    suggested_model: { slug: string; display_name: string } | null;
  } | null;
  models: {
    model: string;
    display_name: string | null;
    cost_usd: number;
    percent: number;
    call_count: number;
  }[];
}

/** Spec 059: today's spending is far above this member's usual. Shown only today. */
function UnusualSpending({ alert, limited }: { alert: NonNullable<Spending["alert"]>; limited: boolean }) {
  const m = alert.suggested_model;
  const why: Record<string, string> = {
    expensive_model:
      "用的模型較貴。" +
      (m
        ? `日常工作可以換成主力模型 ${m.display_name}，同樣的工作花費少很多。重要、規則很多或不能出錯的工作，仍建議用能力較強的模型。`
        : ""),
    long_context: "對話太長：每一步都會重讀整段對話。做完一件事就開新對話，可以省下很多。",
    burst: "短時間大量使用：若不是你本人，請到「開始使用」頁撤銷可疑的金鑰；也請確認程式沒有重複執行。",
  };
  const fast = alert.reasons.includes("fast");
  why.fast = "若不是你本人，請到「開始使用」頁撤回可疑的金鑰；也請確認程式沒有重複執行。";
  const lines = alert.reasons.map((r) => why[r]).filter(Boolean);
  return (
    <Alert>
      <AlertDescription className="space-y-1">
        <p className="font-medium">{fast ? "今天有一段時間用得很快。" : "今天花得比平常多。"}{!limited && "你仍可照常使用。"}</p>
        <ul className="list-disc space-y-1 pl-5">
          {lines.map((l) => (
            <li key={l}>{l}</li>
          ))}
        </ul>
      </AlertDescription>
    </Alert>
  );
}

/** Spec 062: one percentage first; where it went is one tap away. Own data only.
 * Supplementary, so it disappears quietly if the request fails. */
export function SpendingCard() {
  const q = useQuery<Spending, ApiError>({
    queryKey: ["me", "spending"],
    queryFn: () => api<Spending>("/me/spending"),
  });
  if (!q.data?.quota || !Array.isArray(q.data.models)) return null;
  const s = q.data;
  const cost = (usd: number) => formatCost(usd, s.twd_per_usd);

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">本月用量</CardTitle>
        <CardDescription>只有你和管理員看得到</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {s.alert && <UnusualSpending alert={s.alert} limited={s.quota.enforced} />}
        {s.slowed && (
          <Alert>
            <AlertDescription>
              你這一小時用得非常快，現在每次呼叫會多等幾秒。用量降下來就會自動恢復，不用聯絡管理員。
            </AlertDescription>
          </Alert>
        )}
        <QuotaBar quota={s.quota} monthCost={cost(s.month_usd)} />
        {s.has_unpriced && (
          <p className="text-xs text-amber-700">⚠ 有些用量的模型還沒定價，實際用量比顯示的多</p>
        )}
        {s.models.length > 0 && (
          <details className="rounded-md border p-3">
            <summary className="cursor-pointer text-sm font-medium">用在哪些模型</summary>
            <ul className="mt-3 space-y-2">
              {s.models.map((m) => (
                <li key={m.model}>
                  <div className="flex justify-between gap-2 text-sm">
                    <span className="min-w-0 truncate">{m.display_name ?? m.model}</span>
                    <span className="shrink-0 tabular-nums">{cost(m.cost_usd)}</span>
                  </div>
                  <div className="mt-1 h-1.5 rounded-full bg-muted" aria-hidden>
                    <div className="h-full rounded-full bg-primary" style={{ width: `${m.percent}%` }} />
                  </div>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-xs text-muted-foreground">
              本月共 {cost(s.month_usd)}，今天 {cost(s.today_usd)}（台灣時間）
            </p>
          </details>
        )}
      </CardContent>
    </Card>
  );
}
