import { useQuery } from "@tanstack/react-query";

import { ApiError, api } from "@/lib/api-client";

export interface Price {
  input_per_1k: string;
  output_per_1k: string;
  cached_input_per_1k?: string;
  price_unit?: string;
  price_per_unit?: string;
}

export interface SourceOption {
  id: string;
  name: string;
  supplier: string;
  credential: string;
  price: Price | null;
  problem: string | null;
  same_name: boolean;
  /** Its price against today's; null when they cannot be compared. */
  times: number | null;
}

export interface SourceRow {
  slug: string;
  display_name: string;
  current_id: string | null;
  price: Price | null;
  spent_30d_usd: number;
  options: SourceOption[];
}

export const useModelSources = () =>
  useQuery<{ models: SourceRow[] }, ApiError>({
    queryKey: ["admin", "model-sources"],
    queryFn: () => api("/admin/model-sources"),
  });
