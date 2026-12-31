import { priceTable, usageRate, useEstimates, type CatalogPrice } from "@/lib/estimates";
import { useModelRoles } from "@/lib/model-roles";

const NOTICE_DAYS = 30;
const recent = (at?: string | null) => !!at && Date.now() - Date.parse(at) < NOTICE_DAYS * 86_400_000;

/** How fast I would use up my quota on this model; the original price only on request. */
export function ModelCost({
  slug,
  price,
  changedAt,
  showPrice = false,
}: {
  slug: string;
  price: CatalogPrice | null;
  changedAt?: string | null;
  /** One tap away on the model's own page; lists only say how fast it uses the quota. */
  showPrice?: boolean;
}) {
  const data = useEstimates();
  const { configured, roleOf } = useModelRoles();
  const e = data?.models?.[slug];
  const rate = e ? usageRate(e) : null;
  // Everyday models keep working after the quota is gone.
  const everyday = configured && roleOf(slug).role === "everyday";
  const table = price ? priceTable(price, data?.twd_per_usd) : null;
  return (
    <div className="space-y-2 text-sm">
      {rate && (
        <div>
          <div className="font-medium tabular-nums">使用速率：每天{rate.percent}</div>
          <div className="text-xs text-muted-foreground">占本月額度；{everyday && !e?.enough_for_month ? "額度用完仍可使用" : rate.lasts}</div>
        </div>
      )}
      {!table && <div className="text-muted-foreground">還沒有定價</div>}
      {table && showPrice && (
        <details>
          <summary className="cursor-pointer text-muted-foreground">查看原價</summary>
        <dl className="mt-2 text-xs text-muted-foreground">
          <div>{table.per}</div>
          {table.rows.map((r) => (
            <div key={r.label} className="flex flex-wrap justify-between gap-x-3">
              <dt>{r.label}</dt>
              <dd className="tabular-nums">{r.twd ? `${r.usd}（${r.twd}）` : r.usd}</dd>
            </div>
          ))}
        </dl>
        </details>
      )}
      {table && showPrice && recent(changedAt) && (
        <div className="text-xs text-muted-foreground">
          價格於 {new Date(changedAt!).toLocaleDateString("zh-TW", { month: "long", day: "numeric" })} 調整
        </div>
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
