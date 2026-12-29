import { useQuery } from "@tanstack/react-query";

import { ApiError, api } from "@/lib/api-client";

/** Groups I manage (spec 063). Separate from the admin ones on purpose. */
export interface MyGroup {
  id: string;
  name: string;
  note: string | null;
  starts_at: string | null;
  ends_at: string | null;
  active: boolean;
  total_usd: number | null;
  new_accounts: boolean;
  can_shorten: boolean;
}
export interface MyGroups {
  groups: MyGroup[];
  can_open: { max_usd: number; left: number } | null;
}
export interface GroupPerson {
  id: string;
  login_name: string;
  display_name: string | null;
  is_manager: boolean;
  is_temporary: boolean;
  can_reset: boolean;
  percent: number | null;
  joined_at: string;
}
export interface MyGroupDetail extends MyGroup {
  used_percent: number | null;
  members: GroupPerson[];
}
export interface JoinCode {
  id: string;
  code: string;
  max_uses: number;
  uses: number;
  expires_at: string;
  disabled: boolean;
}

export const MY_GROUPS_KEY = ["me", "groups"];

export function useMyGroups() {
  return useQuery<MyGroups, ApiError>({ queryKey: MY_GROUPS_KEY, queryFn: () => api("/me/groups") });
}

/** The code goes after `#`, so it never reaches a server log. */
export const joinLink = (code: string) => `${window.location.origin}/join#${code}`;
export const codeFromHash = (hash: string) => decodeURIComponent(hash.replace(/^#/, ""));

export function codeState(c: JoinCode, now = Date.now()): string | null {
  if (c.disabled) return "已停用";
  if (new Date(c.expires_at).getTime() <= now) return "已過期";
  if (c.uses >= c.max_uses) return "人數已滿";
  return null;
}
