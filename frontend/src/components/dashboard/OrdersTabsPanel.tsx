import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ClipboardList, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ActionCard } from "@/components/dashboard/ActionCard";
import {
  DashboardPanel,
  DashboardPanelListBody,
  dashboardPanelEmptyClass,
  dashboardPanelLoadingClass,
} from "@/components/dashboard/DashboardPanel";
import { api } from "@/api/client";
import { useActionQueue } from "@/hooks/useActionQueue";
import {
  buildClosedRoundTrips,
  closedRoundTripCloseIso,
  closedRoundTripPrices,
  isFailedTrade,
  isPendingTrade,
  orderTypeLabel,
  priceTypeLabel,
  statusLabel,
} from "@/lib/tradeUtils";
import { refetchTradingData } from "@/live";
import { cn, formatCurrency, formatIstTime, parseUtcIso } from "@/lib/utils";
import type { TradeExecution } from "@/types";

type TabId = "pending" | "completed" | "failed";

const IST = "Asia/Kolkata";

function istDateKey(iso: string): string {
  return parseUtcIso(iso).toLocaleDateString("en-CA", { timeZone: IST });
}

function todayIstKey(): string {
  return new Date().toLocaleDateString("en-CA", { timeZone: IST });
}

function TabButton({
  active,
  onClick,
  count,
  children,
}: {
  active: boolean;
  onClick: () => void;
  count?: number;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "inline-flex items-center gap-1 px-2 py-0.5 text-xs font-medium transition-colors border-b-2 -mb-px",
        active
          ? "border-primary text-foreground"
          : "border-transparent text-muted-foreground hover:text-foreground"
      )}
    >
      {children}
      {count != null && count > 0 && (
        <span className="text-[10px] tabular-nums text-muted-foreground">{count}</span>
      )}
    </button>
  );
}

function CompletedLegLine({ leg }: { leg: TradeExecution }) {
  return (
    <p className="text-xs text-muted-foreground truncate pl-4">
      <span className="text-foreground/80">{orderTypeLabel(leg.order_type)}</span>
      {" · "}
      {priceTypeLabel(leg.price_type)} · Qty {leg.quantity} ·{" "}
      {leg.price != null ? formatCurrency(leg.price) : "—"}
      {" · "}
      {formatIstTime(leg.executed_at)}
      {leg.order_id && (
        <span className="font-mono text-[10px] opacity-70"> · {leg.order_id}</span>
      )}
    </p>
  );
}

function CompletedOrdersList({
  executions,
  syncNotice,
}: {
  executions: TradeExecution[];
  syncNotice?: string | null;
}) {
  const roundTrips = useMemo(
    () => buildClosedRoundTrips(executions),
    [executions]
  );

  const groupedBuyIds = useMemo(
    () => new Set(roundTrips.map((t) => t.buy.id)),
    [roundTrips]
  );

  const orphanLegs = useMemo(
    () =>
      executions.filter(
        (e) =>
          !groupedBuyIds.has(e.id) &&
          !(e.parent_execution_id && groupedBuyIds.has(e.parent_execution_id))
      ),
    [executions, groupedBuyIds]
  );

  if (roundTrips.length === 0 && orphanLegs.length === 0) {
    return (
      <div className={dashboardPanelEmptyClass}>
        <ClipboardList className="h-5 w-5 opacity-40" />
        <p className="text-xs">No completed orders yet.</p>
      </div>
    );
  }

  return (
    <DashboardPanelListBody
      notice={
        syncNotice ? (
          <p className="text-[10px] text-muted-foreground shrink-0 mb-1">
            {syncNotice}
          </p>
        ) : undefined
      }
    >
      {roundTrips.map((trip) => {
        const { buy, sell, realizedPnl } = trip;
        const { buyPrice, sellPrice } = closedRoundTripPrices(trip);
        const closeTime = formatIstTime(closedRoundTripCloseIso(trip));

        return (
          <div key={buy.id} className="py-2 px-0.5 space-y-1 border-b border-border/40 last:border-0">
            <div className="flex items-center gap-2 min-w-0">
              <span
                className={cn(
                  "text-xs font-semibold shrink-0",
                  buy.direction === "CE"
                    ? "text-green-500"
                    : buy.direction === "PE"
                      ? "text-red-400"
                      : "text-muted-foreground"
                )}
              >
                {buy.direction}
              </span>
              <p
                className="font-mono text-sm truncate flex-1 min-w-0"
                title={buy.option_symbol ?? buy.instrument_key}
              >
                {buy.option_symbol ?? buy.instrument_key}
              </p>
              {buy.sandbox && (
                <span className="text-[10px] text-amber-600 dark:text-amber-400 shrink-0">
                  Paper
                </span>
              )}
              <span className="text-[10px] text-muted-foreground shrink-0 tabular-nums">
                {closeTime}
              </span>
            </div>
            {buyPrice != null && sellPrice != null && (
              <p className="text-xs font-medium tabular-nums">
                {formatCurrency(buyPrice)} → {formatCurrency(sellPrice)}
                {realizedPnl != null && (
                  <span
                    className={cn(
                      " ml-2",
                      realizedPnl >= 0 ? "text-green-500" : "text-red-400"
                    )}
                  >
                    {realizedPnl >= 0 ? "+" : ""}
                    {formatCurrency(realizedPnl)}
                  </span>
                )}
              </p>
            )}
            <CompletedLegLine leg={buy} />
            {sell && <CompletedLegLine leg={sell} />}
          </div>
        );
      })}
      {orphanLegs.map((e) => (
        <div key={e.id} className="py-2 px-0.5 space-y-0.5">
          <div className="flex items-center gap-2 min-w-0">
            <span
              className={cn(
                "text-xs font-semibold shrink-0",
                e.direction === "CE"
                  ? "text-green-500"
                  : e.direction === "PE"
                    ? "text-red-400"
                    : "text-muted-foreground"
              )}
            >
              {e.direction ?? orderTypeLabel(e.order_type)}
            </span>
            <p
              className="font-mono text-sm truncate flex-1 min-w-0"
              title={e.option_symbol ?? e.instrument_key}
            >
              {e.option_symbol ?? e.instrument_key}
            </p>
            <span className="text-[10px] text-muted-foreground shrink-0 tabular-nums">
              {formatIstTime(e.executed_at)}
            </span>
          </div>
          <CompletedLegLine leg={e} />
        </div>
      ))}
    </DashboardPanelListBody>
  );
}

function FailedOrdersList({
  executions,
  syncNotice,
}: {
  executions: TradeExecution[];
  syncNotice?: string | null;
}) {
  if (executions.length === 0) {
    return (
      <div className={dashboardPanelEmptyClass}>
        <ClipboardList className="h-5 w-5 opacity-40" />
        <p className="text-xs">No failed orders.</p>
      </div>
    );
  }

  return (
    <DashboardPanelListBody
      notice={
        syncNotice ? (
          <p className="text-[10px] text-muted-foreground shrink-0 mb-1">
            {syncNotice}
          </p>
        ) : undefined
      }
    >
      {executions.map((e) => (
        <div key={e.id} className="py-2 px-0.5 space-y-1 border-b border-border/40 last:border-0">
          <div className="flex items-center gap-2 min-w-0">
            <span
              className={cn(
                "text-xs font-semibold shrink-0",
                e.direction === "CE"
                  ? "text-green-500"
                  : e.direction === "PE"
                    ? "text-red-400"
                    : "text-muted-foreground"
              )}
            >
              {e.direction ?? orderTypeLabel(e.order_type)}
            </span>
            <p
              className="font-mono text-sm truncate flex-1 min-w-0"
              title={e.option_symbol ?? e.instrument_key}
            >
              {e.option_symbol ?? e.instrument_key}
            </p>
            <span className="text-[10px] font-medium text-red-500 shrink-0">
              {statusLabel(e.status)}
            </span>
            <span className="text-[10px] text-muted-foreground shrink-0 tabular-nums">
              {formatIstTime(e.executed_at)}
            </span>
          </div>
          <p className="text-xs text-muted-foreground pl-0.5">
            <span className="text-foreground/80">{orderTypeLabel(e.order_type)}</span>
            {" · "}
            {priceTypeLabel(e.price_type)}
            {e.price != null ? ` · ${formatCurrency(e.price)}` : ""}
            {" · Qty "}
            {e.quantity}
          </p>
          {e.status_detail && (
            <p className="text-[11px] text-red-400/90 pl-0.5 leading-snug">{e.status_detail}</p>
          )}
        </div>
      ))}
    </DashboardPanelListBody>
  );
}

interface Props {
  className?: string;
  targetPoints?: number;
  stopLossPoints?: number;
  onSetExitOrders?: (config: import("./exitOrderTypes").ExitOrdersConfig) => void;
}

export function OrdersTabsPanel({
  className,
  targetPoints = 15,
  stopLossPoints = 15,
  onSetExitOrders,
}: Props) {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<TabId>("pending");
  const [syncNotice, setSyncNotice] = useState<string | null>(null);
  const { actions, executions, canPlaceOrders, isLoading } = useActionQueue();

  const pendingFromActions = useMemo(
    () =>
      actions.filter(
        (item) =>
          item.type === "pending_order" &&
          istDateKey(item.execution.executed_at) === todayIstKey()
      ),
    [actions]
  );

  const todayExecutions = useMemo(
    () =>
      executions.filter((e) => {
        try {
          return istDateKey(e.executed_at) === todayIstKey();
        } catch {
          return true;
        }
      }),
    [executions]
  );

  const pendingExecutions = useMemo(
    () => todayExecutions.filter(isPendingTrade),
    [todayExecutions]
  );

  const failedExecutions = useMemo(
    () =>
      todayExecutions
        .filter(isFailedTrade)
        .sort(
          (a, b) =>
            parseUtcIso(b.executed_at).getTime() - parseUtcIso(a.executed_at).getTime()
        ),
    [todayExecutions]
  );

  const completedExecutions = useMemo(
    () =>
      todayExecutions
        .filter((e) => e.status === "completed" || e.status === "cancelled")
        .sort(
          (a, b) =>
            parseUtcIso(b.executed_at).getTime() - parseUtcIso(a.executed_at).getTime()
        ),
    [todayExecutions]
  );

  const completedTradeCount = useMemo(
    () => buildClosedRoundTrips(completedExecutions).length,
    [completedExecutions]
  );

  const pendingCount = Math.max(pendingFromActions.length, pendingExecutions.length);

  const syncMutation = useMutation({
    mutationFn: api.syncOrders,
    onSuccess: (data) => {
      if (data.rate_limited && (data.retry_after_seconds ?? 0) > 0) {
        setSyncNotice(
          `Upstox paused (${data.retry_after_seconds}s) — retrying shortly.`
        );
      } else if (data.synced > 0) {
        setSyncNotice(`Updated ${data.synced} order(s).`);
      } else {
        setSyncNotice(null);
      }
      refetchTradingData(queryClient);
    },
    onError: (err: Error) => setSyncNotice(err.message),
  });

  const tabActions = (
    <div className="flex items-center gap-2">
      <div className="flex items-center gap-3 border-b border-border/50">
        <TabButton
          active={activeTab === "pending"}
          onClick={() => setActiveTab("pending")}
          count={pendingCount}
        >
          Pending
        </TabButton>
        <TabButton
          active={activeTab === "completed"}
          onClick={() => setActiveTab("completed")}
          count={completedTradeCount || completedExecutions.length}
        >
          Completed
        </TabButton>
        <TabButton
          active={activeTab === "failed"}
          onClick={() => setActiveTab("failed")}
          count={failedExecutions.length}
        >
          Failed
        </TabButton>
      </div>
      <Button
        variant="ghost"
        size="sm"
        className="h-6 w-6 p-0"
        disabled={syncMutation.isPending}
        onClick={() => syncMutation.mutate()}
        title="Refresh order status"
      >
        <RefreshCw
          className={cn("h-3 w-3", syncMutation.isPending && "animate-spin")}
        />
      </Button>
    </div>
  );

  return (
    <DashboardPanel id="orders-panel" title="Orders" className={className} actions={tabActions}>
      {activeTab === "pending" &&
        (isLoading && pendingFromActions.length === 0 ? (
          <p className={dashboardPanelLoadingClass}>Loading…</p>
        ) : pendingFromActions.length === 0 ? (
          <div className={dashboardPanelEmptyClass}>
            <ClipboardList className="h-5 w-5 opacity-40" />
            <p className="text-xs">No pending orders.</p>
          </div>
        ) : (
          <DashboardPanelListBody
            notice={
              syncNotice ? (
                <p className="text-[10px] text-muted-foreground shrink-0 mb-1">
                  {syncNotice}
                </p>
              ) : undefined
            }
          >
            {pendingFromActions.map((item) => (
              <ActionCard
                key={item.id}
                item={item}
                lotSize={65}
                canPlaceOrders={canPlaceOrders}
                targetPoints={targetPoints}
                stopLossPoints={stopLossPoints}
                compact
                onPlaceOrder={() => {}}
                onSetExitOrders={onSetExitOrders}
              />
            ))}
          </DashboardPanelListBody>
        ))}

      {activeTab === "completed" && (
        <CompletedOrdersList
          executions={completedExecutions}
          syncNotice={syncNotice}
        />
      )}

      {activeTab === "failed" && (
        <FailedOrdersList executions={failedExecutions} syncNotice={syncNotice} />
      )}
    </DashboardPanel>
  );
}
