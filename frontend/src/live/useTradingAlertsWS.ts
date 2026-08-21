/**
 * Trading lifecycle on /ws/alerts — orders, portfolio, signals.
 * Separate channel from live NIFTY/chart /ws/market.
 */
import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useWebSocket } from "@/hooks/useWebSocket";
import { refetchTradingData } from "@/live/refetchTrading";
import { useMarketStore } from "@/stores/marketStore";
import type { AlertPayload } from "@/types";

function isSystemBuyEvent(data: Record<string, unknown>): boolean {
  const origin = String(data.trade_origin ?? "").toLowerCase();
  if (origin !== "system") return false;
  const orderType = String(data.order_type ?? "buy").toLowerCase();
  if (orderType === "sell") return false;
  const phase = String(data.phase ?? "").toLowerCase();
  if (phase.includes("sell") || phase.includes("exit")) return false;
  return true;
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
      refetchTradingData(queryClient);
      if (isSystemBuyEvent(msg.data ?? {})) {
        setActiveAlert(systemBuyAlert(msg.data ?? {}));
      }
    } else if (
      msg.event === "breakout_confirmed" ||
      msg.event === "order_update" ||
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
