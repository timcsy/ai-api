import { formatCost } from "@/lib/money";
import { quotaLine, unitPrice, useEstimates, type CatalogPrice } from "@/lib/estimates";

/** What this model costs me: a day of my own kind of work, or the unit price. */
export function ModelCost({ slug, price }: { slug: string; price: CatalogPrice | null }) {
  const data = useEstimates();
  const e = data?.models?.[slug];
  if (e) {
    const quota = quotaLine(e);
    return (
      <div>
        <div className="font-medium tabular-nums">每天約 {formatCost(e.daily_usd, data.twd_per_usd)}</div>
        {quota && <div className="text-xs text-muted-foreground">{quota}</div>}
      </div>
    );
  }
  return (
    <div className="text-sm text-muted-foreground">
      {price ? unitPrice(price, data?.twd_per_usd) : "還沒有定價"}
    </div>
  );
}

/** Says once per page whose habits the numbers assume. */
export function EstimateBasis({ className = "" }: { className?: string }) {
  const data = useEstimates();
  if (!data?.models || Object.keys(data.models).length === 0) return null;
  return (
    <p className={`text-sm text-muted-foreground ${className}`}>
      {data.basis === "own"
        ? "花費照你近 30 天平常一天的用量估算，只供比較；實際會因工作內容而不同。"
        : "你的使用紀錄還不夠，先用一般人平常一天的用量估算，只供比較；實際會因工作內容而不同。"}
    </p>
  );
}
