import { useQuery } from "@tanstack/react-query";

import { ApiError, api } from "@/lib/api-client";
import { formatCost } from "@/lib/money";

export interface Estimate {
  daily_usd: number;
  percent_per_day: number | null;
  days_left: number | null;
  enough_for_month: boolean | null;
}

interface EstimatesResp {
  basis: "own" | "typical";
  twd_per_usd: number | null;
  models: Record<string, Estimate>;
}

export interface CatalogPrice {
  input_per_1k: string;
  output_per_1k: string;
  cached_input_per_1k?: string;
  price_unit?: string;
  price_per_unit?: string;
}

export function useEstimates() {
  return useQuery<EstimatesResp, ApiError>({
    queryKey: ["me", "estimates"],
    queryFn: () => api<EstimatesResp>("/me/estimates"),
    staleTime: 5 * 60_000,
  }).data;
}

const UNIT: Record<string, string> = {
  page: "頁", query: "次查詢", character: "字元", image: "張", second: "秒", minute: "分鐘",
};

export interface PriceRow {
  label: string;
  usd: string;
  twd: string | null; // null: no exchange rate set
}

/** The provider's own price in both currencies, in a unit people can read. */
export function priceTable(
  p: CatalogPrice,
  rate: number | null | undefined,
): { per: string; rows: PriceRow[] } {
  const row = (label: string, usd: number): PriceRow => ({
    label,
    usd: formatCost(usd, null, { exact: true }),
    twd: rate ? formatCost(usd, rate, { exact: true }) : null,
  });
  if (p.price_unit && p.price_per_unit) {
    const unit = UNIT[p.price_unit] ?? p.price_unit;
    // One character costs far less than a cent; a thousand is readable.
    const thousand = p.price_unit === "character";
    return {
      per: thousand ? `每千${unit}` : `每${unit}`,
      rows: [row("價格", Number(p.price_per_unit) * (thousand ? 1000 : 1))],
    };
  }
  const rows = [row("輸入", Number(p.input_per_1k) * 1000)];
  if (p.cached_input_per_1k != null) rows.push(row("重複讀取", Number(p.cached_input_per_1k) * 1000));
  rows.push(row("輸出", Number(p.output_per_1k) * 1000));
  return { per: "每百萬 token", rows };
}

/** How fast my kind of work uses up the month's quota; null while there is none. */
export function usageRate(e: Estimate): { percent: string; lasts: string } | null {
  if (e.percent_per_day === null || e.days_left === null) return null;
  return {
    percent: e.percent_per_day < 0.1 ? "不到 0.1%" : `約 ${e.percent_per_day}%`,
    lasts: e.enough_for_month
      ? "這個月都夠用"
      : e.days_left === 0
        ? "剩下的不到一天份"
        : `大約還能用 ${e.days_left} 天`,
  };
}
