import { priceTable, usageRate, useEstimates, type CatalogPrice } from "@/lib/estimates";

/** The model's price in both currencies, and how fast I would use up my quota on it. */
export function ModelCost({ slug, price }: { slug: string; price: CatalogPrice | null }) {
  const data = useEstimates();
  const e = data?.models?.[slug];
  const rate = e ? usageRate(e) : null;
  const table = price ? priceTable(price, data?.twd_per_usd) : null;
  return (
    <div className="space-y-2 text-sm">
      {rate && (
        <div>
          <div className="font-medium tabular-nums">使用速率：每天{rate.percent}</div>
          <div className="text-xs text-muted-foreground">占本月額度；{rate.lasts}</div>
        </div>
      )}
      {table ? (
        <dl className="text-xs text-muted-foreground">
          <div>{table.per}</div>
          {table.rows.map((r) => (
            <div key={r.label} className="flex flex-wrap justify-between gap-x-3">
              <dt>{r.label}</dt>
              <dd className="tabular-nums">{r.twd ? `${r.usd}（${r.twd}）` : r.usd}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <div className="text-muted-foreground">還沒有定價</div>
      )}
    </div>
  );
}

/** Says once per page whose habits the numbers assume. */
export function EstimateBasis({ className = "" }: { className?: string }) {
  const data = useEstimates();
  const models = Object.values(data?.models ?? {});
  if (!data || models.length === 0) return null;
  return (
    <p className={`text-sm text-muted-foreground ${className}`}>
      {models.every((e) => usageRate(e) === null)
        ? "額度開始計算後，這裡會顯示每個模型每天約用掉本月額度的幾 %。"
        : data.basis === "own"
          ? "使用速率照你近 30 天平常一天的用量估算，只供比較；實際會因工作內容而不同。"
          : "你的使用紀錄還不夠，使用速率先照一般人平常一天的用量估算，只供比較；實際會因工作內容而不同。"}
    </p>
  );
}
