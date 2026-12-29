import { Link } from "react-router-dom";

import { useMoney, type Currency } from "@/contexts/money";
import { useRunsOneOrg } from "@/lib/organizations";
import { cn } from "@/lib/utils";

const OPTIONS: { value: Currency; label: string }[] = [
  { value: "TWD", label: "台幣" },
  { value: "USD", label: "美金" },
];

/** Changes every amount in the admin area at once. */
export function CurrencySwitch() {
  const { currency, rate, setCurrency } = useMoney();
  const runsOneOrg = useRunsOneOrg();
  if (rate === null && runsOneOrg) return null; // only platform admins can set the rate
  if (rate === null) {
    return (
      <Link
        to="/admin/observability/budget"
        className="text-xs text-muted-foreground underline underline-offset-4"
      >
        金額以美金顯示；設定匯率後可換成台幣
      </Link>
    );
  }
  return (
    <div role="group" aria-label="顯示幣別" className="inline-flex rounded-md border text-xs">
      {OPTIONS.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={currency === o.value}
          onClick={() => setCurrency(o.value)}
          className={cn(
            "px-3 py-1 first:rounded-l-md last:rounded-r-md",
            currency === o.value
              ? "bg-primary text-primary-foreground"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
