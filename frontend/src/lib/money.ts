export interface CostOptions {
  /** One call can cost a fraction of a cent: show it instead of "less than". */
  fine?: boolean;
  /** Prices: small ones differ far below a cent, so keep their digits. */
  exact?: boolean;
}

const fixed = (n: number, digits: number) =>
  n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });

/** Costs are recorded in USD; `rate` is TWD per USD from the budget settings.
 * Without a rate, show USD rather than guess one. */
export function formatCost(
  usd: number,
  rate: number | null | undefined,
  { fine = false, exact = false }: CostOptions = {},
): string {
  const symbol = rate ? "NT$" : "US$";
  const n = usd * (rate || 1);
  const least = rate ? 0.1 : 0.01;
  if (exact) return `${symbol}${n.toLocaleString("en-US", { maximumFractionDigits: rate && n >= 1 ? 2 : 6 })}`;
  if (fine && n > 0 && n < 1) return `${symbol}${fixed(n, 4)}`;
  if (n > 0 && n < least) return `不到 ${symbol}${least}`;
  const digits = rate ? (n > 0 && n < 10 ? 1 : 0) : 2;
  return `${symbol}${fixed(n, digits)}`;
}

export const round = (n: number, digits: number) => Number(n.toFixed(digits));
