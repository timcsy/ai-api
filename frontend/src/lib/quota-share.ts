import { useQuery } from "@tanstack/react-query";

import { ApiError, api } from "@/lib/api-client";

/** How much of one month's quota something took. */
export function shareOf(usd: number, quotaUsd: number): string {
  const p = (usd / quotaUsd) * 100;
  if (p <= 0) return "0%";
  if (p < 0.1) return "不到 0.1%";
  return `${p < 10 ? Number(p.toFixed(1)) : Math.round(p)}%`;
}

/**
 * Members see their own use as a share of the quota, never as money: an amount
 * reads like credit to spend. Null until there is a quota to compare with.
 */
export function useQuotaShare(): ((usd: number) => string) | null {
  const size = useQuery<{ quota_usd?: number | null }, ApiError>({
    queryKey: ["me", "spending"],
    queryFn: () => api("/me/spending"),
  }).data?.quota_usd;
  return size ? (usd) => shareOf(usd, size) : null;
}
