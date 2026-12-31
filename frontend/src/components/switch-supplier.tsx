import * as React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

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
import { useToast } from "@/components/ui/use-toast";
import { useMoney } from "@/contexts/money";
import { ApiError, api } from "@/lib/api-client";
import { type Price, type SourceOption, type SourceRow } from "@/lib/model-sources";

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

/** Where one public name goes now, and one button per other supplier that has it. */
export function SupplierCell({ row }: { row: SourceRow }) {
  const [to, choose] = React.useState<SourceOption | null>(null);
  const current = row.options.find((o) => o.id === row.current_id);
  const twins = row.options.filter((o) => o.same_name && o.id !== row.current_id);
  const others = row.options.filter((o) => !o.same_name && o.id !== row.current_id);
  const blocked = twins.filter((o) => o.problem !== null);
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        {current ? (
          <Badge>{label(current, row.options)}</Badge>
        ) : (
          <Badge variant="secondary">自動（同類金鑰輪流）</Badge>
        )}
        {twins.map((o) => (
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
        ))}
        {others.length > 0 && (
          <select
            aria-label={`${row.display_name} 改接其他模型`}
            className="h-9 w-24 rounded-md border border-input bg-background px-2 text-sm text-muted-foreground"
            value=""
            onChange={(e) => choose(others.find((x) => x.id === e.target.value) ?? null)}
          >
            <option value="">改接…</option>
            {others.map((o) => (
              <option key={o.id} value={o.id} disabled={o.problem !== null}>
                {label(o, row.options)} · {o.name}
              </option>
            ))}
          </select>
        )}
      </div>
      {current && !current.same_name && (
        <div className="break-all text-xs text-muted-foreground">實際模型：{current.name}</div>
      )}
      {blocked.map((o) => (
        <div key={o.id} className="text-xs text-amber-700">
          還不能改用 {label(o, row.options)}：{o.problem}
        </div>
      ))}
      {to && <SwitchDialog key={to.id} row={row} to={to} close={() => choose(null)} />}
    </div>
  );
}
