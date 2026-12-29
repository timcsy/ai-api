import { useQuery } from "@tanstack/react-query";
import * as React from "react";

import { AuthContext } from "@/contexts/auth";
import { ApiError, api } from "@/lib/api-client";

export interface Organization {
  id: string;
  name: string;
  is_default: boolean;
  disabled: boolean;
  created_at: string;
  member_count: number;
  admins: { id: string; email: string; display_name: string | null }[];
  limit_usd: number | null;
  when_used_up: "everyday" | "stop";
  member_quota_usd: number | null;
  spent_usd: number;
  /** The rest only when looking at one. */
  runs_out_on?: string | null;
  platform?: { total_usd: number; organizations_usd: number; others_spent_usd: number } | null;
}

/** True for someone who runs one organisation and is not a platform admin. Only
 * decides what to show: the server refuses the rest anyway. */
export function useRunsOneOrg(): boolean {
  const m = React.useContext(AuthContext)?.member;
  return m?.is_org_admin === true && m.is_admin !== true;
}

export const ORGS_KEY = ["organizations"];

/** Platform admins only. */
export function useOrganizations() {
  const isPlatformAdmin = React.useContext(AuthContext)?.member?.is_admin === true;
  return useQuery<Organization[], ApiError>({
    queryKey: ORGS_KEY,
    queryFn: () => api<Organization[]>("/admin/organizations"),
    enabled: isPlatformAdmin,
    staleTime: 60_000,
  });
}

/** id → name, or null while there is only one: then nobody needs to see it. */
export function useOrgNames(): Record<string, string> | null {
  const { data } = useOrganizations();
  return data && data.length > 1 ? Object.fromEntries(data.map((o) => [o.id, o.name])) : null;
}
