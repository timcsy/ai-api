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

/** What the provider charges, for models without a daily estimate. */
export function unitPrice(p: CatalogPrice, rate: number | null | undefined): string {
  if (p.price_unit && p.price_per_unit) {
    const unit = UNIT[p.price_unit] ?? p.price_unit;
    // One character costs far less than a cent; a thousand is readable.
    return p.price_unit === "character"
      ? `每千${unit}約 ${formatCost(Number(p.price_per_unit) * 1000, rate)}`
      : `每${unit}約 ${formatCost(Number(p.price_per_unit), rate)}`;
  }
  return `每百萬 token 輸入約 ${formatCost(Number(p.input_per_1k) * 1000, rate)}、輸出約 ${formatCost(Number(p.output_per_1k) * 1000, rate)}`;
}

export function quotaLine(e: Estimate): string | null {
  if (e.percent_per_day === null || e.days_left === null) return null;
  const share = e.percent_per_day < 0.1 ? "不到 0.1%" : `約 ${e.percent_per_day}%`;
  if (e.enough_for_month) return `每天占本月額度${share}，這個月都夠用`;
  if (e.days_left === 0) return `每天占本月額度${share}，剩下的不到一天份`;
  return `每天占本月額度${share}，大約還能用 ${e.days_left} 天`;
}
