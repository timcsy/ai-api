import * as React from "react";
import { useLocation } from "react-router-dom";

import { AllocationList } from "@/components/allocation-list";
import { MemberUsageCharts } from "@/components/member-usage-charts";
import { TimeRangeSelect } from "@/components/time-range-select";
import { UsageSummary } from "@/components/usage-summary";
import { presetRange } from "@/lib/time-range";

/** Everything beyond the one percentage, loaded only when somebody opens it. */
export function UsageDetails() {
  const { hash } = useLocation();
  const [open, setOpen] = React.useState(hash === "#usage");
  const [range, setRange] = React.useState(() => presetRange("month"));
  const ref = React.useRef<HTMLDetailsElement>(null);
  React.useEffect(() => {
    if (hash !== "#usage") return;
    setOpen(true);
    ref.current?.scrollIntoView?.();
  }, [hash]);
  return (
    <details
      id="usage"
      ref={ref}
      open={open}
      onToggle={(e) => setOpen(e.currentTarget.open)}
      className="scroll-mt-20 rounded-lg border bg-background p-4"
    >
      <summary className="cursor-pointer font-medium">詳細用量</summary>
      {open && (
        <div className="mt-4 space-y-6">
          <UsageSummary />
          <div className="flex flex-wrap items-end justify-between gap-2">
            <h2 className="text-lg font-semibold">用量圖表</h2>
            <TimeRangeSelect value={range} onChange={setRange} />
          </div>
          <MemberUsageCharts range={range} />
          <AllocationList />
        </div>
      )}
    </details>
  );
}
