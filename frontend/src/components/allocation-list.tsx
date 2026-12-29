import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { useMoney } from "@/contexts/money";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { ModelRoleBadge, ModelRoleHint } from "@/components/model-role-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Switch } from "@/components/ui/switch";
import { ApiError, api } from "@/lib/api-client";
import { statusLabel } from "@/lib/status-label";

interface Allocation {
  id: string;
  member_id: string;
  subject_snapshot: string;
  resource_model: string;
  display_name?: string | null;
  status: string;
  created_at: string;
  revoked_at: string | null;
  quota_tokens_per_month?: number | null;
  quota_cost_usd_per_month?: string | null;
  cost_used_this_month?: string | null;
  price?: { input_per_1k: string; output_per_1k: string; cached_input_per_1k?: string } | null;
}

interface UsageByAlloc {
  breakdown?: { group_key: string; total_tokens: number }[];
}

/**
 * The models this member has used, each linking to its own calls and settings.
 */
export function AllocationList() {
  const { format } = useMoney();
  const [includeRevoked, setIncludeRevoked] = React.useState(false);

  const query = useQuery<Allocation[], ApiError>({
    queryKey: ["me", "allocations"],
    queryFn: () => api<Allocation[]>("/me/allocations"),
  });

  // This-month usage per allocation, for the quota view on each card. Degrades
  // quietly (empty map) on error — quota line just falls back to "—".
  const usageByAlloc = useQuery<UsageByAlloc, ApiError>({
    queryKey: ["me", "usage", "by-allocation"],
    queryFn: () => api<UsageByAlloc>("/me/usage?group_by=allocation"),
  });
  const usedByAlloc = React.useMemo(() => {
    const m = new Map<string, number>();
    for (const b of usageByAlloc.data?.breakdown ?? []) m.set(b.group_key, b.total_tokens);
    return m;
  }, [usageByAlloc.data]);

  const filtered = React.useMemo(() => {
    if (!query.data) return [];
    return includeRevoked
      ? query.data
      : query.data.filter((a) => a.status === "active");
  }, [query.data, includeRevoked]);

  return (
    <>
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-xl font-semibold">用過的模型</h2>
          <div className="flex items-center gap-2">
            <Switch
              id="include-revoked"
              checked={includeRevoked}
              onCheckedChange={setIncludeRevoked}
            />
            <Label htmlFor="include-revoked">含已撤回</Label>
          </div>
        </div>

        <ModelRoleHint />

        {query.isLoading && <p className="text-muted-foreground">載入中…</p>}

        {query.error && (
          <Alert variant="destructive">
            <AlertDescription className="flex items-center justify-between">
              <span>無法載入：{query.error.message}</span>
              <Button size="sm" variant="outline" onClick={() => void query.refetch()}>
                重試
              </Button>
            </AlertDescription>
          </Alert>
        )}

        {query.data && filtered.length === 0 && (
          <Card>
            <CardContent className="py-8 space-y-4 text-sm text-muted-foreground">
              <p className="text-center">
                你還沒有用過任何模型。到
                <Link to="/start" className="underline">開始使用</Link>選一個工具就能開始。
              </p>
            </CardContent>
          </Card>
        )}

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {filtered.map((a) => (
            <Link key={a.id} to={`/dashboard/models/${a.id}`}>
              <Card className="hover:bg-accent transition-colors cursor-pointer">
                <CardHeader>
                  <div className="flex items-center justify-between gap-2">
                    <CardTitle className="text-lg min-w-0 truncate">{a.display_name ?? a.resource_model}</CardTitle>
                    <Badge variant={a.status === "active" ? "default" : "secondary"} className="shrink-0">
                      {statusLabel(a.status)}
                    </Badge>
                  </div>
                  <ModelRoleBadge slug={a.resource_model} className="w-fit" />
                  <CardDescription className="space-y-0.5 text-xs">
                    <span className="block">
                      呼叫用模型名稱：<span className="font-mono text-foreground">{a.resource_model}</span>
                    </span>
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-2 text-xs text-muted-foreground">
                  {a.status === "active" && (
                    a.quota_tokens_per_month != null ? (
                      <div className="space-y-1">
                        <div className="text-foreground">
                          本月已用 {(usedByAlloc.get(a.id) ?? 0).toLocaleString()} / {a.quota_tokens_per_month.toLocaleString()}
                        </div>
                        <Progress
                          value={Math.min(100, Math.round(((usedByAlloc.get(a.id) ?? 0) / a.quota_tokens_per_month) * 100))}
                        />
                      </div>
                    ) : null
                  )}
                  {a.status === "active" && a.quota_cost_usd_per_month != null && (() => {
                    const used = Number(a.cost_used_this_month ?? 0);
                    const cap = Number(a.quota_cost_usd_per_month);
                    const near = cap > 0 && used / cap >= 0.8;
                    return (
                      <div className="space-y-1">
                        <div className={near ? "text-destructive" : "text-foreground"}>
                          本月花費 {format(used)} / 上限 {format(cap)}
                          {near && "（接近上限）"}
                        </div>
                        <Progress value={cap > 0 ? Math.min(100, Math.round((used / cap) * 100)) : 0} />
                      </div>
                    );
                  })()}
                  <div>
                    現價（每 1M）：
                    {a.price
                      ? <span className="font-mono break-words">輸入 {format(Number(a.price.input_per_1k) * 1000, { exact: true })} / 輸出 {format(Number(a.price.output_per_1k) * 1000, { exact: true })}{a.price.cached_input_per_1k && ` / 快取 ${format(Number(a.price.cached_input_per_1k) * 1000, { exact: true })}`}</span>
                      : <span>未定價</span>}
                  </div>
                  <div>建立於 {new Date(a.created_at).toLocaleString("zh-TW")}</div>
                </CardContent>
              </Card>
            </Link>
          ))}
        </div>
      </section>

    </>
  );
}
