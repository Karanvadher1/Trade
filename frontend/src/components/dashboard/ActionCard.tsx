import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Check, Square, X } from "lucide-react";
import { Button, buttonVariants } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { api } from "@/api/client";
import { refetchTradingData } from "@/live";
import { cn, formatCurrency, formatIstTime, formatNumber } from "@/lib/utils";
import { lookupOptionLtp, useMarketStore } from "@/stores/marketStore";
import type { ActionItem } from "@/types/actionQueue";
import type { BuyChecklistItem } from "@/types";
import {
  defaultSellTarget,
  defaultStopLoss,
  heldLongQuantity,
  needsSellPlacement,
  sellableQuantity,
} from "@/lib/tradeUtils";
import type { PlaceOrderConfig } from "./placeOrderTypes";
import type { ExitOrdersConfig } from "./exitOrderTypes";
import { ModifyOrderDialog } from "./ModifyOrderDialog";

function BuyChecklist({ items }: { items: BuyChecklistItem[] }) {
  if (!items.length) return null;
  const doneCount = items.filter((i) => i.done).length;
  const next = items.find((i) => !i.done);
  return (
    <div className="mt-1.5 pt-1.5 border-t border-border/60 space-y-1">
      <p className="text-[10px] text-muted-foreground tabular-nums">
        Criteria · {doneCount}/{items.length}
        {next ? ` · next: ${next.label}` : " · all clear"}
      </p>
      <ul className="space-y-0.5">
        {items.map((item) => (
          <li
            key={item.id}
            className={cn(
              "flex items-start gap-1.5 text-[11px] leading-snug",
              item.done ? "text-muted-foreground" : "text-foreground"
            )}
            title={item.detail ?? undefined}
          >
            <span
              className={cn(
                "mt-0.5 flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-[3px] border",
                item.done
                  ? "border-green-500/70 bg-green-500/15 text-green-500"
                  : "border-muted-foreground/40"
              )}
              aria-checked={item.done}
              role="checkbox"
            >
              {item.done ? (
                <Check className="h-2.5 w-2.5" strokeWidth={3} />
              ) : (
                <Square className="h-2.5 w-2.5 opacity-0" />
              )}
            </span>
            <span className="min-w-0">
              <span>{item.label}</span>
              {!item.done && item.detail ? (
                <span className="block text-[10px] text-muted-foreground truncate">
                  {item.detail}
                </span>
              ) : null}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

interface Props {
  item: ActionItem;
  highlighted?: boolean;
  lotSize: number;
  canPlaceOrders: boolean;
  targetPoints: number;
  stopLossPoints?: number;
  compact?: boolean;
  onPlaceOrder: (config: PlaceOrderConfig) => void;
  onSetExitOrders?: (config: ExitOrdersConfig) => void;
  /** Remove this card from Available trades (X). */
  onDismiss?: () => void;
}

function useLiveDirectionLtp(direction: string): number | null {
  const cePremium = useMarketStore((s) => s.cePremium);
  const pePremium = useMarketStore((s) => s.pePremium);
  const ceInstrumentKey = useMarketStore((s) => s.ceInstrumentKey);
  const peInstrumentKey = useMarketStore((s) => s.peInstrumentKey);
  const optionLtps = useMarketStore((s) => s.optionLtps);
  useMarketStore((s) => s.ltpTickSeq);
  if (direction === "CE") {
    if (ceInstrumentKey) {
      const fromMap = lookupOptionLtp(ceInstrumentKey, optionLtps);
      if (fromMap != null) return fromMap;
    }
    return cePremium;
  }
  if (direction === "PE") {
    if (peInstrumentKey) {
      const fromMap = lookupOptionLtp(peInstrumentKey, optionLtps);
      if (fromMap != null) return fromMap;
    }
    return pePremium;
  }
  return null;
}

function formatStrike(strike: number | null): string {
  if (strike == null) return "—";
  return Number.isInteger(strike)
    ? strike.toLocaleString("en-IN")
    : formatNumber(strike);
}

function buildBuyConfig(
  item: ActionItem,
  lotSize: number,
  live?: {
    instrumentKey?: string | null;
    optionSymbol?: string | null;
  }
): PlaceOrderConfig | null {
  if (item.type !== "signal") return null;
  return {
    symbol: live?.optionSymbol || item.optionSymbol,
    direction: item.direction,
    strike: item.strikePrice,
    ltp: item.currentLtp,
    defaultSide: "buy",
    allowedSides: ["buy"],
    defaultQuantity: lotSize,
    lotSize,
    source:
      item.signal?.id
        ? {
            kind: "signal",
            signalId: item.signal.id,
            signal: item.signal,
            setup: item.setup,
          }
        : {
            kind: "breakout",
            direction: item.direction as "CE" | "PE",
            niftyLtp: item.setup.breakout_price,
            timeframe: item.timeframe,
            setupId: item.setup.id,
            instrumentKey:
              live?.instrumentKey ||
              item.signal?.instrument_key ||
              undefined,
            optionSymbol:
              live?.optionSymbol ||
              item.optionSymbol ||
              item.signal?.option_symbol ||
              undefined,
          },
  };
}

function buildExitConfig(
  item: ActionItem,
  lotSize: number,
  targetPoints: number,
  stopLossPoints: number
): ExitOrdersConfig | null {
  if (item.type !== "in_position" && item.type !== "broker_position") return null;
  if (!item.executionId) return null;
  const entry = item.entryPrice ?? 0;
  if (entry <= 0) return null;
  const qty =
    item.type === "in_position"
      ? (needsSellPlacement(item.execution)
          ? sellableQuantity(item.execution)
          : heldLongQuantity(item.execution))
      : item.quantity;
  if (qty <= 0) return null;
  const suggestedTarget =
    item.type === "in_position" ? item.suggestedTarget : defaultSellTarget(entry, targetPoints);
  return {
    executionId: item.executionId,
    symbol: item.optionSymbol,
    direction: item.direction,
    entryPrice: entry,
    quantity: qty,
    lotSize,
    ltp: item.currentLtp,
    defaultTargetPrice: suggestedTarget > 0 ? suggestedTarget : defaultSellTarget(entry, targetPoints),
    defaultStopLossPrice: defaultStopLoss(entry, stopLossPoints),
  };
}

export function ActionCard({
  item,
  highlighted,
  lotSize,
  canPlaceOrders,
  targetPoints,
  stopLossPoints = 15,
  compact = false,
  onPlaceOrder,
  onSetExitOrders = () => {},
  onDismiss,
}: Props) {
  const queryClient = useQueryClient();
  const directionLtp = useLiveDirectionLtp(item.direction);
  const ceStrike = useMarketStore((s) => s.ceStrike);
  const peStrike = useMarketStore((s) => s.peStrike);
  const ceInstrumentKey = useMarketStore((s) => s.ceInstrumentKey);
  const peInstrumentKey = useMarketStore((s) => s.peInstrumentKey);
  const ceSymbol = useMarketStore((s) => s.ceSymbol);
  const peSymbol = useMarketStore((s) => s.peSymbol);
  const { data: market } = useQuery({
    queryKey: ["market"],
    queryFn: api.getMarketOverview,
    enabled: item.type === "signal" && item.strikePrice == null,
    staleTime: 30000,
    retry: 1,
  });
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [modifyOpen, setModifyOpen] = useState(false);

  const invalidateAll = async () => {
    refetchTradingData(queryClient);
  };

  const ignoreMutation = useMutation({
    mutationFn: () => {
      if (item.type !== "signal" || !item.signalId) {
        throw new Error("No signal to ignore");
      }
      return api.ignoreSignal(item.signalId);
    },
    onSuccess: async () => {
      setMessage(null);
      await queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
      await queryClient.invalidateQueries({ queryKey: ["chart-trade-overlay"] });
      await invalidateAll();
    },
    onError: (err: Error) => setMessage(err.message),
  });

  const dismissTrade = () => {
    // Remove from UI immediately (survives overlay polling).
    onDismiss?.();
    if (item.type === "signal" && item.signalId) {
      ignoreMutation.mutate();
    }
  };

  const cancelPendingMutation = useMutation({
    mutationFn: () => {
      if (item.type !== "pending_order") throw new Error("Invalid action");
      return api.cancelOrder(item.executionId, item.leg);
    },
    onSuccess: async () => {
      setMessage("Order cancelled");
      try {
        await api.syncOrders();
      } catch {
        // ignore
      }
      await invalidateAll();
    },
    onError: (err: Error) => setMessage(err.message),
    onSettled: () => setBusy(false),
  });

  const sellMarketMutation = useMutation({
    mutationFn: () => {
      if (item.type !== "in_position" && item.type !== "broker_position") {
        throw new Error("Invalid action");
      }
      if (!item.executionId) throw new Error("No execution to close");
      return api.closePosition(item.executionId);
    },
    onSuccess: async () => {
      setMessage("Sold at market");
      try {
        await api.syncOrders();
      } catch {
        // ignore
      }
      await invalidateAll();
    },
    onError: (err: Error) => setMessage(err.message),
    onSettled: () => setBusy(false),
  });

  const openBuy = () => {
    const liveKey =
      item.direction === "CE" ? ceInstrumentKey : peInstrumentKey;
    const liveSym =
      item.direction === "CE" ? ceSymbol : peSymbol;
    const config = buildBuyConfig(item, lotSize, {
      instrumentKey: liveKey,
      optionSymbol: liveSym || item.optionSymbol,
    });
    if (config) onPlaceOrder(config);
  };

  const openExitOrders = () => {
    const config = buildExitConfig(item, lotSize, targetPoints, stopLossPoints);
    if (config) onSetExitOrders(config);
  };

  const buyCriteriaMet =
    item.type !== "signal" ||
    !item.buyChecklist ||
    item.buyChecklist.length === 0 ||
    item.buyChecklist.every((criterion) => criterion.done);
  const nextBuyCriterion =
    item.type === "signal"
      ? item.buyChecklist?.find((criterion) => !criterion.done)
      : undefined;

  const renderActions = () => {
    if (item.type === "signal") {
      return (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            disabled={!canPlaceOrders || !buyCriteriaMet}
            title={
              !buyCriteriaMet
                ? nextBuyCriterion
                  ? `Waiting: ${nextBuyCriterion.label}${
                      nextBuyCriterion.detail ? ` — ${nextBuyCriterion.detail}` : ""
                    }`
                  : "Waiting for remaining buy criteria"
                : undefined
            }
            onClick={openBuy}
          >
            Buy
          </Button>
          <Link to="/chart" className={buttonVariants({ size: "sm", variant: "ghost" })}>
            Chart
          </Link>
        </div>
      );
    }

    if (item.type === "in_position" || item.type === "broker_position") {
      const qty =
        item.type === "in_position"
          ? heldLongQuantity(item.execution)
          : item.quantity;
      if (qty <= 0) return null;
      const showTargetSl =
        item.type === "in_position"
          ? needsSellPlacement(item.execution)
          : Boolean(item.executionId);
      return (
        <div className="flex flex-wrap gap-1.5">
          <Button
            size="sm"
            variant="destructive"
            disabled={busy || !canPlaceOrders || sellMarketMutation.isPending}
            onClick={(e) => {
              e.stopPropagation();
              setBusy(true);
              setMessage(null);
              sellMarketMutation.mutate();
            }}
          >
            {sellMarketMutation.isPending ? "Selling…" : "Sell"}
          </Button>
          {showTargetSl && (
            <Button
              size="sm"
              variant="outline"
              disabled={!canPlaceOrders}
              onClick={(e) => {
                e.stopPropagation();
                openExitOrders();
              }}
            >
              Target &amp; SL
            </Button>
          )}
        </div>
      );
    }

    if (item.type === "pending_order") {
      return (
        <div className="flex flex-wrap gap-1.5">
          <Button
            size="sm"
            variant="destructive"
            disabled={busy || cancelPendingMutation.isPending}
            onClick={(e) => {
              e.stopPropagation();
              setBusy(true);
              setMessage(null);
              cancelPendingMutation.mutate();
            }}
          >
            {cancelPendingMutation.isPending ? "Cancelling…" : "Cancel"}
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={(e) => {
              e.stopPropagation();
              setModifyOpen(true);
            }}
          >
            Modify
          </Button>
        </div>
      );
    }

    return null;
  };

  const liveLtp =
    item.type === "signal"
      ? (directionLtp ?? item.currentLtp)
      : (item.currentLtp ?? directionLtp);

  const positionQty =
    item.type === "in_position"
      ? heldLongQuantity(item.execution)
      : item.type === "broker_position"
        ? item.quantity
        : 0;
  const isPosition =
    (item.type === "in_position" || item.type === "broker_position") &&
    positionQty > 0;
  const isPending = item.type === "pending_order";

  const cardClass = cn(
    "transition-colors",
    compact
      ? "py-2 px-0.5 space-y-1.5"
      : "rounded-lg border p-4 space-y-3",
    !compact &&
      (highlighted
        ? "border-primary bg-primary/5 ring-1 ring-primary/30"
        : "border-border bg-card"),
    compact && highlighted && "bg-primary/5 -mx-0.5 px-1 rounded-sm",
    isPosition &&
      canPlaceOrders &&
      (compact ? "cursor-pointer hover:bg-muted/30" : "cursor-pointer hover:border-primary/40"),
    isPending &&
      (compact ? "cursor-pointer hover:bg-muted/30" : "cursor-pointer hover:border-primary/30")
  );

  const signalStrike =
    item.type === "signal"
      ? (item.strikePrice ??
        (item.direction === "CE"
          ? (market?.ce_option.strike_price ?? ceStrike)
          : (market?.pe_option.strike_price ?? peStrike)) ??
        null)
      : null;

  const renderPositionBody = () => {
    if (item.type !== "in_position" && item.type !== "broker_position") return null;
    const qty = item.quantity;
    const entry = item.entryPrice;
    const purchasedAt = item.purchasedAt;
    return (
      <p className="text-xs text-muted-foreground tabular-nums mt-0.5 truncate">
        <span className="text-foreground/90">
          Qty {qty}
          {entry != null ? ` @ ${formatCurrency(entry)}` : ""}
        </span>
        {purchasedAt && (
          <span className="text-muted-foreground/80 ml-1.5">
            · Bought {formatIstTime(purchasedAt)}
          </span>
        )}
        {item.unrealizedPnl != null && (
          <span
            className={cn(
              "ml-2",
              item.unrealizedPnl >= 0 ? "text-green-500" : "text-red-400"
            )}
          >
            {item.unrealizedPnl >= 0 ? "+" : ""}
            {formatCurrency(item.unrealizedPnl)}
          </span>
        )}
      </p>
    );
  };

  const renderPendingBody = () => {
    if (item.type !== "pending_order") return null;
    const e = item.execution;
    const exitKind =
      e.exit_role === "sl" || e.price_type === "sl"
        ? "SL"
        : e.exit_role === "target"
          ? "Target"
          : e.price_type === "market"
            ? "Market"
            : "Limit";
    const exitPx =
      exitKind === "SL"
        ? (e.trigger_price ?? e.price ?? e.target_price ?? item.limitPrice)
        : (e.target_price ?? e.price ?? item.limitPrice);
    const entryPx = e.entry_price;
    const qty = item.quantity;

    if (item.leg === "buy") {
      return (
        <p className="text-xs text-muted-foreground tabular-nums mt-0.5 truncate">
          <span className="text-foreground/90">
            Qty {qty}
            {item.limitPrice != null
              ? ` @ ${formatCurrency(item.limitPrice)}`
              : " @ Market"}
          </span>
          <span className="text-muted-foreground/80 ml-1.5">Buy {exitKind}</span>
        </p>
      );
    }

    // Sell / Target / SL pending: entry · exit type
    return (
      <p className="text-xs text-muted-foreground tabular-nums mt-0.5 truncate">
        {entryPx != null && (
          <>
            <span className="text-foreground/90">
              Qty {qty} @ {formatCurrency(entryPx)}
            </span>
            <span className="mx-1.5 text-border">|</span>
          </>
        )}
        <span
          className={cn(
            "font-medium",
            exitKind === "SL" ? "text-red-400" : "text-foreground/90"
          )}
        >
          {exitKind}
        </span>
        <span className="text-foreground/90">
          {" "}
          {qty}
          {exitPx != null ? ` @ ${formatCurrency(exitPx)}` : ""}
        </span>
      </p>
    );
  };

  return (
    <>
      <div
        id={`action-${item.id}`}
        className={cn(cardClass, item.type === "signal" && onDismiss && "relative pr-7")}
        onClick={
          isPosition && canPlaceOrders
            ? openExitOrders
            : isPending
              ? () => setModifyOpen(true)
              : undefined
        }
        onKeyDown={
          isPosition && canPlaceOrders
            ? (e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  openExitOrders();
                }
              }
            : isPending
              ? (e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setModifyOpen(true);
                  }
                }
              : undefined
        }
        role={isPosition || isPending ? "button" : undefined}
        tabIndex={isPosition && canPlaceOrders ? 0 : isPending ? 0 : undefined}
      >
        {item.type === "signal" && onDismiss && (
          <button
            type="button"
            className="absolute top-0.5 right-0 z-10 rounded p-1 text-muted-foreground hover:text-foreground hover:bg-muted/60 transition-colors"
            title="Remove from list"
            aria-label="Remove trade from list"
            disabled={ignoreMutation.isPending}
            onClick={(e) => {
              e.stopPropagation();
              dismissTrade();
            }}
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
        {item.type === "signal" ? (
          <div className="flex items-center justify-between gap-2">
            <div className="min-w-0 flex-1">
              <p className="font-medium text-sm truncate">
                <span
                  className={
                    item.direction === "CE" ? "text-green-500" : "text-red-400"
                  }
                >
                  {item.direction}
                </span>
                <span className="text-muted-foreground mx-1">·</span>
                {formatStrike(signalStrike)}
              </p>
              <p className="text-xs text-muted-foreground truncate mt-0.5">
                {item.timeframe} · Breakout {item.breakoutLabel}
              </p>
            </div>
            <div className="shrink-0 flex flex-col items-end gap-1">
              {liveLtp != null && liveLtp > 0 && (
                <span className="text-sm font-semibold tabular-nums">
                  {formatCurrency(liveLtp)}
                </span>
              )}
              {renderActions()}
            </div>
          </div>
        ) : (
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0 flex-1">
              <div className="flex items-baseline gap-2 min-w-0">
                <p
                  className="font-mono text-sm text-muted-foreground truncate min-w-0"
                  title={item.optionSymbol}
                >
                  {item.optionSymbol}
                </p>
                {((item.type === "pending_order" && item.leg === "buy") ||
                  item.type === "in_position") &&
                  item.execution.trade_origin === "system" && (
                    <Badge
                      variant="outline"
                      className="shrink-0 text-[10px] border-green-500/40 text-green-500"
                    >
                      System buy
                    </Badge>
                  )}
                {liveLtp != null && liveLtp > 0 && (
                  <span className="shrink-0 text-sm font-bold tabular-nums text-foreground tracking-tight">
                    {formatCurrency(liveLtp)}
                  </span>
                )}
              </div>
              {item.type === "in_position" || item.type === "broker_position"
                ? renderPositionBody()
                : renderPendingBody()}
            </div>
            <div className="shrink-0 pl-1">{renderActions()}</div>
          </div>
        )}
        {item.type === "signal" && item.buyChecklist && item.buyChecklist.length > 0 && (
          <BuyChecklist items={item.buyChecklist} />
        )}
        {message && (
          <p
            className={cn(
              "text-xs",
              message.includes("failed") ||
                message.includes("Invalid") ||
                message.includes("Enter")
                ? "text-red-400"
                : "text-green-500"
            )}
          >
            {message}
          </p>
        )}
      </div>
      {item.type === "pending_order" && (
        <ModifyOrderDialog
          execution={item.execution}
          leg={item.leg}
          open={modifyOpen}
          onClose={() => setModifyOpen(false)}
          targetPoints={targetPoints}
        />
      )}
    </>
  );
}
