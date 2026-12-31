import { useQuery } from "@tanstack/react-query";

import { ApiError, api } from "@/lib/api-client";

export interface AttentionItem {
  kind: "stopped" | "unpriced" | "unreachable" | "supplier";
  title: string;
  detail: string;
  to: string;
  allocation_id?: string;
  status?: "paused" | "quarantined";
}

export interface Overview {
  budget: {
    phase: "not_started" | "active" | "ended";
    state: "ample" | "tight" | "saving" | null;
    total_usd: number;
    spent_usd: number;
    month_allotment_usd: number;
    month_spent_usd: number;
    month_forecast_usd: number | null;
    runs_out_on: string | null;
    enough_data: boolean;
    quota_usd: number | null;
    exhausted: boolean;
    organizations_usd?: number;
    unpriced_calls: number;
  } | null;
  period: { start: string; end: string; enforce: boolean } | null;
  suppliers: {
    id: string;
    name: string;
    amount_usd: number | null;
    spent_usd: number;
    percent: number | null;
    runs_out_on: string | null;
    end_date: string | null;
  }[];
  attention: AttentionItem[];
  people_near_limit: { used_up: number; close: number };
  refused_7d: { people: number; calls: number };
  spending: {
    days: number;
    total_usd: number;
    people: { id: string; name: string; email: string | null; cost_usd: number; percent: number; service: boolean }[];
    people_count: number;
    people_rest_usd: number;
    models: { slug: string; name: string; cost_usd: number; percent: number }[];
    models_count: number;
    models_rest_usd: number;
    payers: { personal_usd: number; group_usd: number; service_usd: number; removed_usd: number };
  };
}

export interface MemberMoney {
  month_usd: number;
  personal_usd: number;
  group_usd: number;
  service_usd: number;
  recent_usd: number;
  quota_usd: number | null;
  percent: number | null;
  top_model: string | null;
  last_used_at: string | null;
}

export interface MembersMoney {
  enforced: boolean;
  starts_on: string | null;
  base_usd: number | null;
  members: Record<string, MemberMoney>;
}

export const useOverview = () =>
  useQuery<Overview, ApiError>({ queryKey: ["admin", "overview"], queryFn: () => api("/admin/overview") });

export const useMembersMoney = (enabled: boolean) =>
  useQuery<MembersMoney, ApiError>({
    queryKey: ["admin", "members", "money"],
    queryFn: () => api("/admin/members/money"),
    enabled,
  });
