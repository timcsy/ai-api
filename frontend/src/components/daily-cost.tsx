import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, Tooltip, XAxis, YAxis } from "recharts";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Chart } from "@/components/ui/chart";
import { useMoney } from "@/contexts/money";
import { ApiError, api } from "@/lib/api-client";
import { CHART_COLORS } from "@/lib/time-range";

interface Point {
  ts: string;
  cost_usd: number;
  call_count: number;
}

export function DailyCost({ fromIso, toIso }: { fromIso: string; toIso: string }) {
  const { format } = useMoney();
  const q = useQuery<{ points: Point[] }, ApiError>({
    queryKey: ["admin", "viz", "timeseries", { fromIso, toIso }],
    queryFn: () =>
      api(`/admin/usage/timeseries?bucket=day&from=${encodeURIComponent(fromIso)}&to=${encodeURIComponent(toIso)}`),
  });
  const data = (q.data?.points ?? []).map((p) => ({ ...p, day: p.ts.slice(5, 10) }));
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">每日花費</CardTitle>
      </CardHeader>
      <CardContent>
        <Chart isLoading={q.isLoading} isEmpty={data.length === 0} height={220}>
          <BarChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: 8 }}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="day" fontSize={11} tickLine={false} />
            <YAxis fontSize={11} tickLine={false} width={64} tickFormatter={(v: number) => format(v)} />
            <Tooltip
              formatter={(v: number, _n, item) => [
                `${format(v)}（${(item.payload as Point).call_count.toLocaleString()} 次）`,
                "花費",
              ]}
            />
            <Bar dataKey="cost_usd" fill={CHART_COLORS[0]} radius={[3, 3, 0, 0]} />
          </BarChart>
        </Chart>
      </CardContent>
    </Card>
  );
}
