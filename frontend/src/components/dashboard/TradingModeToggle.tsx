import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FlaskConical, Zap } from "lucide-react";
import { api } from "@/api/client";
import { useAppSettings } from "@/hooks/useAppSettings";
import { refreshAfterTradingModeChange } from "@/lib/refetchTradingData";
import type { AppSettings } from "@/types";
import { cn } from "@/lib/utils";

export function TradingModeToggle() {
  const queryClient = useQueryClient();

  const { data: settings, isLoading } = useAppSettings();

  const { data: auth } = useQuery({
    queryKey: ["auth-status"],
    queryFn: async () => {
      const res = await fetch("/api/v1/auth/status");
      return res.json() as Promise<{
        api_access_blocked?: boolean;
        api_access_message?: string | null;
        paper_trading?: boolean;
        sandbox?: boolean;
      }>;
    },
    staleTime: 0,
  });

  const ipBlocked = auth?.api_access_blocked === true;

  const mutation = useMutation({
    mutationFn: (paperTrading: boolean) =>
      api.updateSettings({ paper_trading: paperTrading }),
    onMutate: async (paperTrading: boolean) => {
      await queryClient.cancelQueries({ queryKey: ["settings"] });
      const previous = queryClient.getQueryData<AppSettings>(["settings"]);
      if (previous) {
        const optimistic = { ...previous, paper_trading: paperTrading };
        queryClient.setQueryData(["settings"], optimistic);
        queryClient.setQueryData(["auth-status"], (old: Record<string, unknown> | undefined) => ({
          ...(old ?? {}),
          paper_trading: paperTrading,
          sandbox: paperTrading,
        }));
      }
      return { previous };
    },
    onError: (_err, _paperTrading, context) => {
      if (context?.previous) {
        queryClient.setQueryData(["settings"], context.previous);
      }
    },
    onSuccess: async (data) => {
      queryClient.setQueryData(["settings"], data);
      await refreshAfterTradingModeChange(queryClient, data);
    },
  });

  const isPaper = settings?.paper_trading !== false;
  const busy = isLoading || mutation.isPending;

  const select = (paper: boolean) => {
    if (busy || paper === isPaper) return;
    mutation.mutate(paper);
  };

  return (
    <div className="shrink-0 space-y-1">
      {ipBlocked && !isPaper && auth?.api_access_message && (
        <p className="text-[10px] text-amber-600 dark:text-amber-400 max-w-xs leading-snug">
          {auth.api_access_message}
        </p>
      )}
      <div
        title={
          isPaper
            ? "Paper mode — orders are simulated (no Upstox IP needed)"
            : ipBlocked
              ? "Live blocked — whitelist static IP in Upstox Developer Apps"
              : "Live mode — orders go to Upstox (static IP must be whitelisted)"
        }
      >
        <div
          className={cn(
            "inline-flex rounded-md border border-border/60 p-0.5",
            busy && "opacity-60 pointer-events-none"
          )}
          role="group"
          aria-label="Paper or live trading"
        >
          <button
            type="button"
            onClick={() => select(true)}
            className={cn(
              "inline-flex items-center gap-1 px-2.5 py-1 text-xs font-medium rounded-sm transition-colors",
              isPaper
                ? "bg-muted text-foreground"
                : "text-muted-foreground hover:text-foreground"
            )}
          >
            <FlaskConical className="h-3.5 w-3.5" />
            Paper
          </button>
          <button
            type="button"
            onClick={() => select(false)}
            className={cn(
              "inline-flex items-center gap-1 px-2.5 py-1 text-xs font-medium rounded-sm transition-colors",
              !isPaper
                ? "bg-primary/15 text-primary"
                : "text-muted-foreground hover:text-foreground"
            )}
          >
            <Zap className="h-3.5 w-3.5" />
            Live
          </button>
        </div>
      </div>
    </div>
  );
}
