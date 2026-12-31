import * as React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { useToast } from "@/components/ui/use-toast";
import { useMoney } from "@/contexts/money";
import { ApiError, api } from "@/lib/api-client";
import { useModelSources, type Price, type SourceOption, type SourceRow } from "@/lib/model-sources";

const PRICES = [
  ["輸入", "input_per_1k"],
  ["快取輸入", "cached_input_per_1k"],
  ["輸出", "output_per_1k"],
] as const;

function difference(times: number | null): string {
  if (times === null) return "";
  const percent = Math.round((times - 1) * 100);
  if (percent === 0) return "價格相同";
  return percent > 0 ? `貴 ${percent}%` : `便宜 ${-percent}%`;
}

function Comparison({ now, then }: { now: Price | null; then: Price | null }) {
  const { format } = useMoney();
  const unit = then?.price_unit ?? now?.price_unit;
  const show = (v: string | undefined, times: number) => (v === undefined ? "—" : format(Number(v) * times, { exact: true }));
  const rows = unit
    ? [["每單位", show(now?.price_per_unit, 1), show(then?.price_per_unit, 1)]]
    : PRICES.filter(([, k]) => now?.[k] || then?.[k]).map(([label, k]) => [label, show(now?.[k], 1000), show(then?.[k], 1000)]);
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="text-left text-muted-foreground">
          <th className="font-normal">{unit ? "" : "每 100 萬 token"}</th>
          <th className="text-right font-normal">現在</th>
          <th className="text-right font-normal">切換後</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, a, b]) => (
          <tr key={label}>
            <td>{label}</td>
            <td className="text-right tabular-nums">{a}</td>
            <td className="text-right font-medium tabular-nums">{b}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Two keys of one supplier need telling apart. */
function label(o: SourceOption, all: SourceOption[]): string {
  const twins = all.filter((x) => x.supplier === o.supplier && x.name === o.name);
  return twins.length > 1 ? `${o.supplier}（${o.credential}）` : o.supplier;
}

interface Result {
  ok: boolean;
  message?: string;
  needs_confirmation?: boolean;
}

function SwitchDialog({ row, to, close }: { row: SourceRow; to: SourceOption; close: () => void }) {
  const qc = useQueryClient();
  const { toast } = useToast();
  const mut = useMutation<Result, ApiError, boolean>({
    mutationFn: (paid) =>
      api("/admin/model-sources", {
        method: "PUT",
        body: JSON.stringify({ slug: row.slug, supplier_model_id: to.id, acknowledge_billable: paid }),
      }),
    onSuccess: (r) => {
      if (!r.ok) return;
      toast({ title: `${row.display_name} 已改用 ${to.supplier}` });
      void qc.invalidateQueries();
      close();
    },
  });
  const paid = mut.data?.needs_confirmation === true;
  const error = mut.error?.message ?? mut.data?.message;
  const current = row.options.find((o) => o.id === row.current_id);
  return (
    <AlertDialog open onOpenChange={(open) => !open && !mut.isPending && close()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {row.display_name} 改用 {to.supplier}？
          </AlertDialogTitle>
          <AlertDialogDescription>
            {to.same_name ? "" : `注意：會改接「${to.name}」，和對外的名字不同。`}
            會先實際呼叫一次，成功才切換。使用者的金鑰與設定都不用改，之後的用量照新價格計算。
          </AlertDialogDescription>
        </AlertDialogHeader>
        <Comparison now={current?.price ?? row.price} then={to.price} />
        <p className="text-sm font-medium">{difference(to.times)}</p>
        {paid && (
          <Alert>
            <AlertDescription>這類模型的測試呼叫會收費（一次）。要繼續嗎？</AlertDescription>
          </Alert>
        )}
        {error && (
          <Alert variant="destructive">
            <AlertDescription className="break-words">沒有切換，一切照舊。原因：{error}</AlertDescription>
          </Alert>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={mut.isPending}>取消</AlertDialogCancel>
          <Button disabled={mut.isPending} onClick={() => mut.mutate(paid)}>
            {mut.isPending ? "測試中…" : error ? "再試一次" : paid ? "收費測試並切換" : "測試並切換"}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function Row({ row, choose }: { row: SourceRow; choose: (o: SourceOption) => void }) {
  const { format } = useMoney();
  const current = row.options.find((o) => o.id === row.current_id);
  const named = row.options.filter((o) => o.same_name);
  const others = row.options.filter((o) => !o.same_name && o.id !== row.current_id);
  const shown = current && !current.same_name ? [current, ...named] : named;
  return (
    <Card>
      <CardContent className="flex flex-wrap items-center justify-between gap-3 p-4">
        <div className="min-w-0">
          <Link to={`/admin/model/${row.slug}`} className="font-medium hover:underline">
            {row.display_name}
          </Link>
          <div className="text-xs text-muted-foreground">近 30 天 {format(row.spent_30d_usd)}</div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {!current && <Badge variant="secondary">自動（同類金鑰輪流）</Badge>}
          {shown.map((o) =>
            o.id === row.current_id ? (
              <Badge key={o.id} className="px-3 py-2">
                ✓ {label(o, row.options)}
                {o.same_name ? "" : ` · ${o.name}`}
              </Badge>
            ) : (
              <Button
                key={o.id}
                size="sm"
                variant="outline"
                disabled={o.problem !== null}
                title={o.problem ?? undefined}
                onClick={() => choose(o)}
              >
                改用 {label(o, row.options)}
                {o.times !== null && <span className="ml-1 text-muted-foreground">{difference(o.times)}</span>}
              </Button>
            ),
          )}
          {others.length > 0 && (
            <select
              aria-label={`${row.display_name} 改接其他模型`}
              className="h-9 max-w-[10rem] rounded-md border border-input bg-background px-2 text-sm text-muted-foreground"
              value=""
              onChange={(e) => {
                const o = others.find((x) => x.id === e.target.value);
                if (o) choose(o);
              }}
            >
              <option value="">其他模型…</option>
              {others.map((o) => (
                <option key={o.id} value={o.id} disabled={o.problem !== null}>
                  {label(o, row.options)} · {o.name}
                </option>
              ))}
            </select>
          )}
        </div>
        {shown.map(
          (o) =>
            o.problem &&
            o.id !== row.current_id && (
              <p key={o.id} className="w-full text-xs text-amber-700">
                還不能改用 {label(o, row.options)}：{o.problem}
              </p>
            ),
        )}
      </CardContent>
    </Card>
  );
}

export function AdminModelSourcesPage() {
  const q = useModelSources();
  const [chosen, setChosen] = React.useState<{ row: SourceRow; to: SourceOption } | null>(null);
  return (
    <div className="container mx-auto max-w-4xl space-y-4 py-8">
      <div>
        <h1 className="text-2xl font-bold">切換供應商</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          左邊是對外的名字，右邊是實際接到哪一家。要讓一家出現在這裡，先到
          <Link to="/admin/providers" className="mx-1 underline">
            供應商
          </Link>
          加入它的模型。
        </p>
      </div>
      {q.error && (
        <Alert variant="destructive">
          <AlertDescription>{q.error.message}</AlertDescription>
        </Alert>
      )}
      {q.isLoading && <p className="text-muted-foreground">載入中…</p>}
      {q.data?.models.map((row) => (
        <Row key={row.slug} row={row} choose={(to) => setChosen({ row, to })} />
      ))}
      {chosen && (
        <SwitchDialog key={chosen.to.id + chosen.row.slug} {...chosen} close={() => setChosen(null)} />
      )}
    </div>
  );
}
