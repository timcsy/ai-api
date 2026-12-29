/** Costs are recorded in USD; `rate` is TWD per USD from the budget settings.
 * Without a rate, show USD rather than guess one. */
export function formatCost(usd: number, rate: number | null | undefined): string {
  if (!rate) return usd > 0 && usd < 0.01 ? "不到 US$0.01" : `US$${usd.toFixed(2)}`;
  const twd = usd * rate;
  if (twd > 0 && twd < 0.1) return "不到 NT$0.1";
  const digits = twd > 0 && twd < 10 ? 1 : 0;
  return `NT$${twd.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}
