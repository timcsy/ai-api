import { useQuery } from "@tanstack/react-query";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError, api } from "@/lib/api-client";

interface Spending {
  today_usd: number;
  month_usd: number;
  share_percent: number | null;
  has_unpriced: boolean;
  models: {
    model: string;
    display_name: string | null;
    cost_usd: number;
    percent: number;
    call_count: number;
  }[];
}

const money = (n: number) => (n > 0 && n < 0.01 ? "不到 $0.01" : `$${n.toFixed(2)}`);

/** Spec 058: what I spent today / this month and on which models. Own data only.
 * Supplementary, so it disappears quietly if the request fails. */
export function SpendingCard() {
  const q = useQuery<Spending, ApiError>({
    queryKey: ["me", "spending"],
    queryFn: () => api<Spending>("/me/spending"),
  });
  if (!Array.isArray(q.data?.models)) return null;
  const s = q.data;

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">我的花費</CardTitle>
        <CardDescription>依台灣時間計算，只有你看得到</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid grid-cols-2 gap-4">
          <div>
            <div className="text-xs text-muted-foreground">今天</div>
            <div className="text-2xl font-bold tabular-nums">{money(s.today_usd)}</div>
          </div>
          <div>
            <div className="text-xs text-muted-foreground">本月</div>
            <div className="text-2xl font-bold tabular-nums">{money(s.month_usd)}</div>
            {s.share_percent !== null && (
              <div className="text-xs text-muted-foreground">
                {s.share_percent === 0 ? "占全校不到 1%" : `約占全校 ${s.share_percent}%`}
              </div>
            )}
          </div>
        </div>
        {s.models.length === 0 ? (
          <p className="text-sm text-muted-foreground">這個月還沒有花費。</p>
        ) : (
          <ul className="space-y-2">
            {s.models.map((m) => (
              <li key={m.model}>
                <div className="flex justify-between gap-2 text-sm">
                  <span className="min-w-0 truncate">{m.display_name ?? m.model}</span>
                  <span className="shrink-0 tabular-nums">{money(m.cost_usd)}</span>
                </div>
                <div className="mt-1 h-1.5 rounded-full bg-muted" aria-hidden>
                  <div className="h-full rounded-full bg-primary" style={{ width: `${m.percent}%` }} />
                </div>
              </li>
            ))}
          </ul>
        )}
        {s.has_unpriced && (
          <p className="text-xs text-amber-700">⚠ 有些用量的模型還沒定價，花費為低估</p>
        )}
      </CardContent>
    </Card>
  );
}
