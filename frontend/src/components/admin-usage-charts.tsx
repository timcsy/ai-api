import { useQuery } from "@tanstack/react-query";

import { DailyCost } from "@/components/daily-cost";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { UsageHeatmap, type HeatCell } from "@/components/usage-heatmap";
import { ApiError, api } from "@/lib/api-client";

/** When people use it: per day, and per hour of the week. */
export function UsageCharts({ fromIso, toIso }: { fromIso: string; toIso: string }) {
  const heatmap = useQuery<{ timezone: string; cells: HeatCell[] }, ApiError>({
    queryKey: ["admin", "viz", "heatmap", { fromIso, toIso }],
    queryFn: () =>
      api(`/admin/usage/heatmap?from=${encodeURIComponent(fromIso)}&to=${encodeURIComponent(toIso)}`),
  });
  return (
    <div className="space-y-6">
      <DailyCost fromIso={fromIso} toIso={toIso} />
      <Card>
        <CardHeader>
          <CardTitle className="text-base">什麼時候用</CardTitle>
          <CardDescription>
            星期 × 小時（時區 {heatmap.data?.timezone ?? "UTC+8"}），依 token 數，顏色越深用得越多；適合看尖峰時段，不代表花費
          </CardDescription>
        </CardHeader>
        <CardContent>
          <UsageHeatmap cells={heatmap.data?.cells ?? []} isLoading={heatmap.isLoading} />
        </CardContent>
      </Card>
    </div>
  );
}
