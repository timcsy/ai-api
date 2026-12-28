import { useQuery } from "@tanstack/react-query";

import { ApiError, api } from "@/lib/api-client";

export type ModelRole = "everyday" | "advanced";

interface ModelRolesResp {
  configured: boolean;
  install_default: string | null;
  models: Record<string, { role: ModelRole; cost_multiple: number | null }>;
}

export const ROLE_LABEL: Record<ModelRole, string> = { everyday: "主力", advanced: "進階" };

/** Spec 058: roles and relative cost of the models this member can see. Until an
 * admin sets a 主力 model (or if the request fails) `configured` is false and every
 * page looks as it did before. */
export function useModelRoles() {
  const q = useQuery<ModelRolesResp, ApiError>({
    queryKey: ["catalog", "model-roles"],
    queryFn: () => api<ModelRolesResp>("/catalog/model-roles"),
    staleTime: 60_000,
  });
  const configured = q.data?.configured === true;
  return {
    configured,
    installDefault: (configured && q.data?.install_default) || null,
    roleOf: (slug: string) =>
      q.data?.models?.[slug] ?? { role: "advanced" as ModelRole, cost_multiple: null },
  };
}
