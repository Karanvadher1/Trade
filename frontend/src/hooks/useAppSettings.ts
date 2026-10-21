import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";

/** Shared settings query — avoid thrashing forms/selects on every focus. */
export function useAppSettings() {
  return useQuery({
    queryKey: ["settings"],
    queryFn: api.getSettings,
    staleTime: 30_000,
  });
}
