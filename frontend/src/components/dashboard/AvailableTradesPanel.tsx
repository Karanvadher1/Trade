import { useEffect, useMemo } from "react";
import { Link } from "react-router-dom";
import { Radar } from "lucide-react";
import { buttonVariants } from "@/components/ui/button";
import { ActionCard } from "@/components/dashboard/ActionCard";
import {
  DashboardPanel,
  DashboardPanelListBody,
  dashboardPanelEmptyClass,
  dashboardPanelLoadingClass,
} from "@/components/dashboard/DashboardPanel";
import { useActionQueue } from "@/hooks/useActionQueue";
import { useAppSettings } from "@/hooks/useAppSettings";
import { useMarketStore } from "@/stores/marketStore";
import type { PlaceOrderConfig } from "@/components/dashboard/placeOrderTypes";

interface Props {
  lotSize: number;
  canPlaceOrders: boolean;
  onPlaceOrder: (config: PlaceOrderConfig) => void;
  className?: string;
}

export function AvailableTradesPanel({
  lotSize,
  canPlaceOrders,
  onPlaceOrder,
  className,
}: Props) {
  const { data: settings } = useAppSettings();
  const autoOn = settings?.auto_execute_trades !== false;
  const activeAlert = useMarketStore((s) => s.activeAlert);
  const highlightedActionId = useMarketStore((s) => s.highlightedActionId);
  const setHighlightedActionId = useMarketStore((s) => s.setHighlightedActionId);
  const { actions, targetPoints, isLoading, canPlaceOrders: hookCanPlace } =
    useActionQueue();

  const canTrade = canPlaceOrders && hookCanPlace;
  const signals = useMemo(
    () => actions.filter((item) => item.type === "signal"),
    [actions]
  );

  const resolvedHighlightId = useMemo(() => {
    if (highlightedActionId) return highlightedActionId;
    if (!activeAlert?.signal_id) return null;
    const match = signals.find(
      (item) =>
        item.signalId === activeAlert.signal_id ||
        item.signal?.id === activeAlert.signal_id
    );
    return match?.id ?? null;
  }, [highlightedActionId, activeAlert?.signal_id, signals]);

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
    <DashboardPanel
      title="Available trades"
      count={signals.length > 0 ? signals.length : undefined}
      className={className}
    >
      {isLoading && signals.length === 0 ? (
        <p className={dashboardPanelLoadingClass}>Loading…</p>
      ) : signals.length === 0 ? (
        <div className={dashboardPanelEmptyClass}>
          <Radar className="h-5 w-5 opacity-40" />
          <p className="text-xs">No buy opportunity right now.</p>
          <Link to="/chart" className={buttonVariants({ size: "sm", variant: "ghost" })}>
            View chart
          </Link>
        </div>
      ) : (
        <DashboardPanelListBody
          notice={
            !canTrade ? (
              <p className="text-[10px] text-muted-foreground px-1 shrink-0 mb-1">
                Connect Upstox and wait for market open to place orders.
              </p>
            ) : autoOn ? (
              <p className="text-[10px] text-muted-foreground px-1 shrink-0 mb-1">
                Auto-execute on — system buys approved signals and places Target
                &amp; SL. You can still buy manually.
              </p>
            ) : undefined
          }
        >
          {signals.map((item) => (
            <ActionCard
              key={item.id}
              item={item}
              highlighted={resolvedHighlightId === item.id}
              lotSize={lotSize}
              canPlaceOrders={canTrade}
              targetPoints={targetPoints}
              compact
              onPlaceOrder={onPlaceOrder}
            />
          ))}
        </DashboardPanelListBody>
      )}
    </DashboardPanel>
  );
}
