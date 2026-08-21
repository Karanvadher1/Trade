import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Briefcase, LogOut } from "lucide-react";
import { ActionCard } from "@/components/dashboard/ActionCard";
import {
  DashboardPanel,
  DashboardPanelListBody,
  dashboardPanelEmptyClass,
  dashboardPanelLoadingClass,
} from "@/components/dashboard/DashboardPanel";
import { Button } from "@/components/ui/button";
import { Dialog, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { useActionQueue } from "@/hooks/useActionQueue";
import { api } from "@/api/client";
import { refetchTradingData } from "@/lib/refetchTradingData";
import type { PlaceOrderConfig } from "@/components/dashboard/placeOrderTypes";
import type { ExitOrdersConfig } from "@/components/dashboard/exitOrderTypes";

interface Props {
  lotSize: number;
  canPlaceOrders: boolean;
  targetPoints: number;
  stopLossPoints: number;
  onPlaceOrder: (config: PlaceOrderConfig) => void;
  onSetExitOrders: (config: ExitOrdersConfig) => void;
  className?: string;
}

function exitAllDisabledReason(
  isLoading: boolean,
  positionCount: number,
  canTrade: boolean
): string | null {
  if (isLoading && positionCount === 0) return "Loading positions…";
  if (positionCount === 0) return "No open positions to exit";
  if (!canTrade) return "Connect Upstox and wait for market open";
  return null;
}

export function OpenPositionsPanel({
  lotSize,
  canPlaceOrders,
  targetPoints,
  stopLossPoints,
  onPlaceOrder,
  onSetExitOrders,
  className,
}: Props) {
  const queryClient = useQueryClient();
  const [confirmExitAll, setConfirmExitAll] = useState(false);
  const [exitMessage, setExitMessage] = useState<string | null>(null);
  const { actions, isLoading, canPlaceOrders: hookCanPlace } =
    useActionQueue();

  const canTrade = canPlaceOrders && hookCanPlace;
  const positions = useMemo(
    () =>
      actions.filter(
        (item) => item.type === "in_position" || item.type === "broker_position"
      ),
    [actions]
  );

  const exitAllMutation = useMutation({
    mutationFn: () => api.exitAllPositions({ segment: "NSE_FO" }),
    onSuccess: async (result) => {
      setConfirmExitAll(false);
      const count = result.order_ids.length;
      setExitMessage(
        count > 0
          ? `Exit orders placed for ${count} position${count === 1 ? "" : "s"}`
          : "Exit all requested — positions will update shortly"
      );
      await api.syncOrders();
      refetchTradingData(queryClient);
    },
    onError: (err: Error) => {
      setExitMessage(err.message);
    },
  });

  const disabledReason = exitAllDisabledReason(
    isLoading,
    positions.length,
    canTrade
  );
  const exitAllEnabled =
    disabledReason == null && !exitAllMutation.isPending;

  const exitAllButton = (
    <Button
      size="sm"
      variant="destructive"
      disabled={!exitAllEnabled}
      title={disabledReason ?? undefined}
      onClick={() => {
        if (!exitAllEnabled) return;
        setExitMessage(null);
        setConfirmExitAll(true);
      }}
    >
      <LogOut className="h-3.5 w-3.5 mr-1" />
      Exit all
    </Button>
  );

  return (
    <>
      <DashboardPanel
        title="Open positions"
        count={positions.length}
        className={className}
        actions={exitAllButton}
      >
        {isLoading && positions.length === 0 ? (
          <p className={dashboardPanelLoadingClass}>Loading…</p>
        ) : positions.length === 0 ? (
          <div className={dashboardPanelEmptyClass}>
            <Briefcase className="h-5 w-5 opacity-40" />
            <p className="text-xs">No open positions.</p>
          </div>
        ) : (
          <DashboardPanelListBody
            notice={
              exitMessage ? (
                <p
                  className={`shrink-0 text-xs px-0.5 mb-1 truncate ${
                    exitMessage.includes("failed") ||
                    exitMessage.includes("Cannot") ||
                    exitMessage.includes("error")
                      ? "text-red-400"
                      : "text-green-500"
                  }`}
                >
                  {exitMessage}
                </p>
              ) : undefined
            }
          >
            {positions.map((item) => (
              <ActionCard
                key={item.id}
                item={item}
                lotSize={lotSize}
                canPlaceOrders={canTrade}
                targetPoints={targetPoints}
                stopLossPoints={stopLossPoints}
                compact
                onPlaceOrder={onPlaceOrder}
                onSetExitOrders={onSetExitOrders}
              />
            ))}
          </DashboardPanelListBody>
        )}
      </DashboardPanel>

      {confirmExitAll && (
        <Dialog
          open={confirmExitAll}
          onClose={() => {
            if (!exitAllMutation.isPending) setConfirmExitAll(false);
          }}
        >
          <DialogTitle>Exit all positions?</DialogTitle>
          <p className="text-sm text-muted-foreground mt-2">
            This will market-sell all open positions shown here (
            {positions.length}). In paper mode this closes tracked trades and
            cancels any Target/SL. This cannot be undone.
          </p>
          <DialogFooter>
            <Button
              variant="outline"
              disabled={exitAllMutation.isPending}
              onClick={() => setConfirmExitAll(false)}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={!exitAllEnabled}
              onClick={() => exitAllMutation.mutate()}
            >
              {exitAllMutation.isPending ? "Exiting…" : "Exit all at market"}
            </Button>
          </DialogFooter>
        </Dialog>
      )}
    </>
  );
}
