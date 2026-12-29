/* eslint-disable react-refresh/only-export-components */
import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";

import { ApiError, api } from "@/lib/api-client";
import { formatCost, type CostOptions } from "@/lib/money";

export type Currency = "TWD" | "USD";
const KEY = "ai-api:currency";

interface Money {
  currency: Currency;
  rate: number | null; // null: not set by an admin, so only USD can be shown
  setCurrency: (c: Currency) => void;
  /** Amounts are stored in USD everywhere; this is the only place they change. */
  format: (usd: number, options?: CostOptions) => string;
}

const MoneyContext = React.createContext<Money>({
  currency: "USD",
  rate: null,
  setCurrency: () => {},
  format: (usd, options) => formatCost(usd, null, options),
});

export const useMoney = () => React.useContext(MoneyContext);

function remembered(): Currency {
  try {
    return localStorage.getItem(KEY) === "USD" ? "USD" : "TWD";
  } catch {
    return "TWD";
  }
}

/** Members always see TWD; in the admin area it is a remembered choice. */
export function MoneyProvider({ children }: { children: React.ReactNode }) {
  const inAdmin = useLocation().pathname.startsWith("/admin");
  const [chosen, setChosen] = React.useState<Currency>(remembered);
  const rate =
    useQuery<{ twd_per_usd: number | null }, ApiError>({
      queryKey: ["exchange-rate"],
      queryFn: () => api("/me/exchange-rate"),
      staleTime: 5 * 60_000,
    }).data?.twd_per_usd ?? null;

  const value = React.useMemo<Money>(() => {
    const currency = rate === null || (inAdmin && chosen === "USD") ? "USD" : "TWD";
    return {
      currency,
      rate,
      setCurrency: (c) => {
        setChosen(c);
        try {
          localStorage.setItem(KEY, c);
        } catch {
          // Private windows may refuse; the choice then lasts until reload.
        }
      },
      format: (usd, options) => formatCost(usd, currency === "TWD" ? rate : null, options),
    };
  }, [inAdmin, chosen, rate]);
  return <MoneyContext.Provider value={value}>{children}</MoneyContext.Provider>;
}
