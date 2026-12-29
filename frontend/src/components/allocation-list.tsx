import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { ModelRoleBadge, ModelRoleHint } from "@/components/model-role-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Switch } from "@/components/ui/switch";
import { ApiError, api } from "@/lib/api-client";
import { per1kToPer1m } from "@/lib/price-format";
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
  token_prefix: string;
  quota_tokens_per_month?: number | null;
  quota_cost_usd_per_month?: string | null;
  cost_used_this_month?: string | null;
  price?: { input_per_1k: string; output_per_1k: string; cached_input_per_1k?: string } | null;
}

interface UsageByAlloc {
  breakdown?: { group_key: string; total_tokens: number }[];
}

/**
 * Phase 22: extracted from the old single-scroll dashboard. The member's
 * "我的分配" list, now the body of the 分配 page.
 */
export function AllocationList() {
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
          <h2 className="text-xl font-semibold">我的分配</h2>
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
              <span>無法載入分配：{query.error.message}</span>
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
                你還沒有用過任何模型。開放的模型不用領取，
                <Link to="/keys" className="underline">建立一把金鑰</Link>就能直接使用。
              </p>
            </CardContent>
          </Card>
        )}

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {filtered.map((a) => (
            <Link key={a.id} to={`/dashboard/allocations/${a.id}`}>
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
                    <span className="block">
                      憑證：<span className="font-mono">{a.token_prefix}…</span>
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
                    ) : (
                      <div>配額：無上限</div>
                    )
                  )}
                  {a.status === "active" && a.quota_cost_usd_per_month != null && (() => {
                    const used = Number(a.cost_used_this_month ?? 0);
                    const cap = Number(a.quota_cost_usd_per_month);
                    const near = cap > 0 && used / cap >= 0.8;
                    return (
                      <div className="space-y-1">
                        <div className={near ? "text-destructive" : "text-foreground"}>
                          本月花費 ${used.toFixed(2)} / 上限 ${cap.toFixed(2)}
                          {near && "（接近上限）"}
                        </div>
                        <Progress value={cap > 0 ? Math.min(100, Math.round((used / cap) * 100)) : 0} />
                      </div>
                    );
                  })()}
                  <div>
                    現價（每 1M）：
                    {a.price
                      ? <span className="font-mono break-words">輸入 ${per1kToPer1m(a.price.input_per_1k)} / 輸出 ${per1kToPer1m(a.price.output_per_1k)}{a.price.cached_input_per_1k && ` / 快取 $${per1kToPer1m(a.price.cached_input_per_1k)}`}</span>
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
