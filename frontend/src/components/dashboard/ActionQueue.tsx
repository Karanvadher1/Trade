import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { RefreshCw, Radar } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button, buttonVariants } from "@/components/ui/button";
import { api } from "@/api/client";
import { useActionQueue } from "@/hooks/useActionQueue";
import { useMarketStore } from "@/stores/marketStore";
import { ActionCard } from "./ActionCard";
import { PlaceOrderDialog } from "./PlaceOrderDialog";
import type { PlaceOrderConfig } from "./placeOrderTypes";

interface Props {
  lotSize: number;
  canPlaceOrders: boolean;
}

export function ActionQueue({ lotSize, canPlaceOrders }: Props) {
  const [orderConfig, setOrderConfig] = useState<PlaceOrderConfig | null>(null);
  const queryClient = useQueryClient();
  const activeAlert = useMarketStore((s) => s.activeAlert);
  const highlightedActionId = useMarketStore((s) => s.highlightedActionId);
  const setHighlightedActionId = useMarketStore((s) => s.setHighlightedActionId);
  const {
    actions,
    targetPoints,
    isLoading,
    canPlaceOrders: hookCanPlace,
  } = useActionQueue();

  const canTrade = canPlaceOrders && hookCanPlace;
  const [syncNotice, setSyncNotice] = useState<string | null>(null);

  const resolvedHighlightId = useMemo(() => {
    if (highlightedActionId) return highlightedActionId;
    if (!activeAlert?.signal_id) return null;
    const match = actions.find(
      (item) =>
        item.type === "signal" &&
        (item.signalId === activeAlert.signal_id ||
          item.signal?.id === activeAlert.signal_id)
    );
    return match?.id ?? null;
  }, [highlightedActionId, activeAlert?.signal_id, actions]);

  const syncMutation = useMutation({
    mutationFn: api.syncOrders,
    onSuccess: (data) => {
      if (data.rate_limited && (data.retry_after_seconds ?? 0) > 0) {
        setSyncNotice(
          `Upstox paused (${data.retry_after_seconds}s) — retrying shortly.`
        );
      } else if (data.synced > 0) {
        setSyncNotice(`Updated ${data.synced} order(s) from broker.`);
      } else {
        setSyncNotice(null);
      }
      void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
      void queryClient.invalidateQueries({ queryKey: ["executions"] });
    },
    onError: (err: Error) => setSyncNotice(err.message),
  });

  useEffect(() => {
    if (!resolvedHighlightId) return;
    const el = document.getElementById(`action-${resolvedHighlightId}`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
    const timer = window.setTimeout(() => setHighlightedActionId(null), 8000);
    return () => window.clearTimeout(timer);
  }, [resolvedHighlightId, setHighlightedActionId]);

  return (
    <Card id="action-queue">
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between gap-2">
          <CardTitle className="text-base flex items-center gap-2">
            Action queue
            {actions.length > 0 && (
              <span className="text-xs font-normal text-muted-foreground">
                ({actions.length})
              </span>
            )}
          </CardTitle>
          <Button
            variant="outline"
            size="sm"
            className="h-8 text-xs"
            disabled={syncMutation.isPending}
            onClick={() => syncMutation.mutate()}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 mr-1.5 ${syncMutation.isPending ? "animate-spin" : ""}`}
            />
            Refresh status
          </Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {syncNotice && (
          <p className="text-xs text-muted-foreground px-1">{syncNotice}</p>
        )}
        {isLoading && actions.length === 0 && (
          <p className="text-sm text-muted-foreground py-4 text-center">
            Loading…
          </p>
        )}

        {!isLoading && actions.length === 0 && (
          <div className="py-8 text-center text-muted-foreground space-y-2">
            <Radar className="h-8 w-8 mx-auto opacity-40" />
            <p className="text-sm">Strategy watching — no action needed.</p>
            <Link to="/chart" className={buttonVariants({ size: "sm", variant: "outline" })}>
              View chart
            </Link>
          </div>
        )}

        {actions.map((item) => (
          <ActionCard
            key={item.id}
            item={item}
            highlighted={resolvedHighlightId === item.id}
            lotSize={lotSize}
            canPlaceOrders={canTrade}
            targetPoints={targetPoints}
            onPlaceOrder={setOrderConfig}
          />
        ))}

        <PlaceOrderDialog
          config={orderConfig}
          open={orderConfig != null}
          onClose={() => setOrderConfig(null)}
          canPlaceOrders={canTrade}
        />

        {!canTrade && actions.some((a) => a.type === "signal") && (
          <p className="text-xs text-muted-foreground px-1">
            Connect Upstox and wait for market open to place orders.
          </p>
        )}
      </CardContent>
    </Card>
  );
}
