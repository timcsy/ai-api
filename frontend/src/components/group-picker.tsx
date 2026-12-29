import * as React from "react";
import { Link } from "react-router-dom";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useGroups } from "@/lib/groups";
import { cn } from "@/lib/utils";

/** Choose groups by tapping them, so nobody has to type a name correctly. */
export function GroupPicker({
  label,
  hint,
  value,
  onChange,
}: {
  label: string;
  hint?: string;
  value: string[];
  onChange: (ids: string[]) => void;
}) {
  const id = React.useId();
  const groups = useGroups();
  const [term, setTerm] = React.useState("");
  const all = groups.data ?? [];
  const shown = all.filter((g) => value.includes(g.id) || g.name.toLowerCase().includes(term.trim().toLowerCase()));
  return (
    <div role="group" aria-labelledby={id}>
      <Label id={id}>{label}</Label>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
      {all.length > 12 && (
        <Input
          className="mt-2 h-9"
          aria-label={`搜尋${label}`}
          placeholder="搜尋群組"
          value={term}
          onChange={(e) => setTerm(e.target.value)}
        />
      )}
      <div className="mt-2 flex max-h-48 flex-wrap gap-2 overflow-y-auto">
        {shown.map((g) => {
          const on = value.includes(g.id);
          return (
            <button
              key={g.id}
              type="button"
              aria-pressed={on}
              onClick={() => onChange(on ? value.filter((x) => x !== g.id) : [...value, g.id])}
              className={cn(
                "max-w-full break-words rounded-full border px-3 py-1 text-left text-sm",
                on ? "border-primary bg-primary text-primary-foreground" : "hover:bg-muted",
              )}
            >
              {on && "✓ "}
              {g.name}
              {!g.active && "（不在期間內）"}
            </button>
          );
        })}
        {groups.data && all.length === 0 && (
          <p className="text-sm text-muted-foreground">
            還沒有群組。
            <Link to="/admin/group" className="ml-1 text-primary underline">
              先建立一個
            </Link>
          </p>
        )}
      </div>
    </div>
  );
}
