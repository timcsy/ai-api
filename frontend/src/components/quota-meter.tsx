import { cn } from "@/lib/utils";

/** How much is used; `mark` is where "on schedule" would be. */
export function Meter({ percent, mark, label }: { percent: number; mark?: number; label: string }) {
  const tone = percent >= 100 ? "bg-destructive" : percent >= 80 ? "bg-amber-500" : "bg-primary";
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.min(percent, 100)}
      className="relative h-2 w-full rounded-full bg-muted"
    >
      <div className={cn("h-2 rounded-full", tone)} style={{ width: `${Math.min(Math.max(percent, 0), 100)}%` }} />
      {mark !== undefined && (
        <div className="absolute -top-1 h-4 w-0.5 bg-foreground/60" style={{ left: `${Math.min(Math.max(mark, 0), 100)}%` }} />
      )}
    </div>
  );
}
