import { useQuery } from "@tanstack/react-query";

import { ApiError, api } from "@/lib/api-client";

/** A model the signed-in person can use right now, with any of their keys. */
export interface MyModel {
  slug: string;
  display_name: string;
  kind: string;
  supports_responses: boolean;
  /** The person's own usage record; null until the first call. */
  allocation_id: string | null;
}

export function useMyModels() {
  return useQuery<MyModel[], ApiError>({
    queryKey: ["me", "models"],
    queryFn: () => api<MyModel[]>("/me/models"),
  });
}
