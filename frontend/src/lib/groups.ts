import { useQuery } from "@tanstack/react-query";

import { ApiError, api } from "@/lib/api-client";

export interface GroupSummary {
  id: string;
  org_id?: string;
  name: string;
  note: string | null;
  starts_at: string | null;
  ends_at: string | null;
  active: boolean;
  member_count: number;
  total_usd: number | null;
  share_usd: number | null;
  used_usd: number;
  open_max_usd: number | null;
  open_max_count: number | null;
}

export interface GroupBudget {
  budget_usd: number | null;
  spent_usd: number | null;
  promised_usd: number;
}
export function useGroupBudget() {
  return useQuery<GroupBudget, ApiError>({
    queryKey: ["admin", "group-budget"],
    queryFn: () => api<GroupBudget>("/admin/group-budget"),
  });
}

export const GROUPS_KEY = ["admin", "groups"];

export function useGroups() {
  return useQuery<GroupSummary[], ApiError>({
    queryKey: GROUPS_KEY,
    queryFn: () => api<GroupSummary[]>("/admin/groups"),
  });
}

/** How someone got into a group. */
export const JOINED_BY: Record<string, string> = {
  manual: "手動加入",
  rule: "規則加入",
  code: "加入碼",
  tag: "由舊標籤轉入",
};

export function groupPeriod(g: Pick<GroupSummary, "starts_at" | "ends_at">): string {
  const day = (iso: string) => new Date(iso).toLocaleString("zh-TW", { dateStyle: "medium", timeStyle: "short" });
  if (g.starts_at && g.ends_at) return `${day(g.starts_at)} 到 ${day(g.ends_at)}`;
  if (g.ends_at) return `到 ${day(g.ends_at)}`;
  if (g.starts_at) return `${day(g.starts_at)} 開始`;
  return "沒有期限";
}

/** ISO → the value of a datetime-local input, in local time; and back. */
export function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}
export const fromLocalInput = (v: string) => (v ? new Date(v).toISOString() : null);

export interface Conditions {
  everyone?: true;
  signin?: "google" | "password";
  email_domain?: string;
  email_suffix?: string;
  name_starts?: string;
  name_ends?: string;
  name_contains?: string;
  name_pattern?: string;
  login_pattern?: string;
}

export interface JoinRule {
  id: string;
  name: string;
  conditions: Conditions;
  group_ids: string[];
  description: string | null;
  enabled: boolean;
  joined: number;
}

/** A rule's conditions in words; every one of them has to hold. */
export function describeConditions(c: Conditions): string {
  if (c.everyone) return "所有人";
  const parts = [
    c.signin && (c.signin === "google" ? "用 Google 登入" : "用帳號密碼登入"),
    c.email_domain && `email 是 @${c.email_domain}`,
    c.email_suffix && `email 結尾是 ${c.email_suffix}`,
    c.name_starts && `帳號開頭是 ${c.name_starts}`,
    c.name_ends && `帳號結尾是 ${c.name_ends}`,
    c.name_contains && `帳號包含 ${c.name_contains}`,
    c.name_pattern && `帳號符合樣式 ${plainPattern(c.name_pattern)}`,
    c.login_pattern && `完整帳號符合樣式 ${plainPattern(c.login_pattern)}`,
  ];
  return parts.filter(Boolean).join("，而且");
}

/** The server anchors patterns; show what was typed. */
export const plainPattern = (p: string) => p.replace(/^\^\(\?:(.*)\)\$$/, "$1");

/** The model that would read a description or a roster; null when none is set. */
export function useWriter() {
  return useQuery<{ model: string | null }, ApiError>({
    queryKey: ["admin", "rule-writer"],
    queryFn: () => api("/admin/join-rules/writer"),
  });
}
