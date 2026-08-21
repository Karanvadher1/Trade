import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";

/** Shared settings query — always refetchable (no long stale cache). */
export function useAppSettings() {
  return useQuery({
    queryKey: ["settings"],
    queryFn: api.getSettings,
    staleTime: 0,
  });
}
