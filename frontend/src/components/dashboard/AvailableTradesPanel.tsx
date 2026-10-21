import { useCallback, useEffect, useMemo, useSyncExternalStore } from "react";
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
import {
  dismissAvailableTradeKeys,
  getDismissedTradeIds,
  isAvailableTradeDismissed,
  subscribeDismissedTrades,
} from "@/lib/dismissedTrades";
import type { PlaceOrderConfig } from "@/components/dashboard/placeOrderTypes";
import type { SignalActionItem } from "@/types/actionQueue";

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
  const setActiveAlert = useMarketStore((s) => s.setActiveAlert);
  const highlightedActionId = useMarketStore((s) => s.highlightedActionId);
  const setHighlightedActionId = useMarketStore((s) => s.setHighlightedActionId);
  const { actions, targetPoints, isLoading, canPlaceOrders: hookCanPlace } =
    useActionQueue();

  const dismissed = useSyncExternalStore(
    subscribeDismissedTrades,
    getDismissedTradeIds,
    getDismissedTradeIds
  );

  const canTrade = canPlaceOrders && hookCanPlace;
  const signals = useMemo(
    () =>
      actions.filter(
        (item): item is SignalActionItem =>
          item.type === "signal" && !isAvailableTradeDismissed(item)
      ),
    [actions, dismissed]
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

  const handleDismiss = useCallback(
    (item: SignalActionItem) => {
      // Hide immediately — do not wait for overlay/API refresh.
      // Keyed by option chain + breakout time so the same instance stays gone,
      // but a later setup on the same chain can appear again.
      dismissAvailableTradeKeys({
        itemId: item.id,
        signalId: item.signalId,
        setupId: item.setup?.id,
        direction: item.direction,
        timeframe: item.timeframe,
        optionSymbol: item.optionSymbol ?? item.signal?.option_symbol,
        breakoutAt:
          item.setup?.breakout_at ??
          item.signal?.triggered_at ??
          item.setup?.confirmed_at ??
          item.setup?.detected_at,
        setupHigh: item.setup?.setup_high,
        setupLow: item.setup?.setup_low,
      });
      if (activeAlert?.signal_id && activeAlert.signal_id === item.signalId) {
        setActiveAlert(null);
      }
      setHighlightedActionId(null);
    },
    [activeAlert?.signal_id, setActiveAlert, setHighlightedActionId]
  );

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
                Auto-execute on — CE/PE buys within 3 min after dual confirm closes.
                Miss-retry in that window. Later breakouts get a new trade id after
                Target/SL. Manual buy still works.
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
              onDismiss={() => handleDismiss(item)}
            />
          ))}
        </DashboardPanelListBody>
      )}
    </DashboardPanel>
  );
}
