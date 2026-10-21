/**
 * Trading lifecycle on /ws/alerts — orders, portfolio, signals.
 * Separate channel from live NIFTY/chart /ws/market.
 */
import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useWebSocket } from "@/hooks/useWebSocket";
import { refetchTradingData } from "@/live/refetchTrading";
import { dismissAvailableTradeKeys } from "@/lib/dismissedTrades";
import { useMarketStore } from "@/stores/marketStore";
import type { AlertPayload } from "@/types";

function isSystemBuyEvent(data: Record<string, unknown>): boolean {
  const origin = String(data.trade_origin ?? "").toLowerCase();
  if (origin !== "system") return false;
  const orderType = String(data.order_type ?? "buy").toLowerCase();
  if (orderType === "sell" || orderType.includes("sell")) return false;
  const status = String(data.status ?? "").toLowerCase();
  if (
    status === "failed" ||
    status === "cancelled" ||
    status === "canceled" ||
    status === "rejected" ||
    status === "submitting"
  ) {
    return false;
  }
  const phase = String(data.phase ?? "").toLowerCase();
  if (
    phase.includes("sell") ||
    phase.includes("exit") ||
    phase === "failed" ||
    phase === "submitting"
  ) {
    return false;
  }
  return true;
}

function isBuyPlacementEvent(data: Record<string, unknown>): boolean {
  const orderType = String(data.order_type ?? "buy").toLowerCase();
  if (orderType === "sell" || orderType.includes("sell")) return false;
  const status = String(data.status ?? "").toLowerCase();
  if (
    status === "failed" ||
    status === "cancelled" ||
    status === "canceled" ||
    status === "rejected"
  ) {
    return false;
  }
  const phase = String(data.phase ?? "").toLowerCase();
  if (phase.includes("sell") || phase.includes("exit") || phase === "failed") {
    return false;
  }
  return Boolean(data.signal_id);
}

/** Remove the available-trade card as soon as a buy is placed. */
function dismissBoughtTrade(data: Record<string, unknown>) {
  const signalId = data.signal_id != null ? String(data.signal_id) : "";
  if (!signalId) return;
  dismissAvailableTradeKeys({
    signalId,
    direction: data.direction != null ? String(data.direction) : undefined,
    timeframe: data.timeframe != null ? String(data.timeframe) : undefined,
    optionSymbol:
      data.option_symbol != null ? String(data.option_symbol) : undefined,
    breakoutAt:
      data.triggered_at != null ? String(data.triggered_at) : undefined,
  });
}

function systemBuyAlert(data: Record<string, unknown>): AlertPayload {
  const premium = Number(data.price ?? data.entry_price ?? data.option_premium ?? 0);
  return {
    kind: "system_buy",
    signal_id: String(data.signal_id ?? ""),
    execution_id: data.execution_id != null ? String(data.execution_id) : undefined,
    direction: String(data.direction ?? ""),
    timeframe: String(data.timeframe ?? ""),
    nifty_value: 0,
    option_symbol: String(data.option_symbol ?? ""),
    option_premium: premium,
    entry_price: premium,
    signal_strength: 0,
    nearest_support: 0,
    nearest_resistance: 0,
    triggered_at: new Date().toISOString(),
    quantity: typeof data.quantity === "number" ? data.quantity : undefined,
    lots: typeof data.lots === "number" ? data.lots : null,
    status: data.status != null ? String(data.status) : undefined,
    trade_origin: "system",
  };
}

export function useTradingAlertsWS() {
  const setActiveAlert = useMarketStore((s) => s.setActiveAlert);
  const queryClient = useQueryClient();

  useWebSocket("/ws/alerts", (data) => {
    const msg = data as { event: string; data: Record<string, unknown> };
    if (msg.event === "signal_triggered") {
      setActiveAlert({
        kind: "signal",
        ...(msg.data as unknown as AlertPayload),
      });
      refetchTradingData(queryClient);
    } else if (msg.event === "order_executed") {
      if (isBuyPlacementEvent(msg.data ?? {})) {
        dismissBoughtTrade(msg.data ?? {});
      }
      refetchTradingData(queryClient);
      if (isSystemBuyEvent(msg.data ?? {})) {
        setActiveAlert(systemBuyAlert(msg.data ?? {}));
      }
    } else if (msg.event === "order_update") {
      if (isBuyPlacementEvent(msg.data ?? {})) {
        dismissBoughtTrade(msg.data ?? {});
      }
      refetchTradingData(queryClient);
    } else if (
      msg.event === "breakout_confirmed" ||
      msg.event === "portfolio_update"
    ) {
      refetchTradingData(queryClient);
    }
  });

  useEffect(() => {
    if ("Notification" in window && Notification.permission === "default") {
      Notification.requestPermission();
    }
  }, []);
}
