import { useQueryClient } from "@tanstack/react-query";
import * as React from "react";

import { chosenOrg, chooseOrg } from "@/lib/api-client";
import { useOrganizations } from "@/lib/organizations";

/** Narrows the whole admin area to one organisation. Hidden while there is only one. */
export function OrgSwitch() {
  const queryClient = useQueryClient();
  const orgs = useOrganizations().data ?? [];
  const [org, setOrg] = React.useState(chosenOrg() ?? "");
  if (orgs.length < 2) return null;
  return (
    <select
      aria-label="顯示哪個組織"
      className="h-8 max-w-44 rounded-md border bg-background px-2 text-xs"
      value={org}
      onChange={(e) => {
        setOrg(e.target.value);
        chooseOrg(e.target.value || null);
        void queryClient.resetQueries({ queryKey: ["admin"] });
      }}
    >
      <option value="">全部組織</option>
      {orgs.map((o) => (
        <option key={o.id} value={o.id}>
          {o.name}
        </option>
      ))}
    </select>
  );
}
