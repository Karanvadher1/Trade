import type {
  AppSettings,
  ChartOverlay,
  DashboardSummary,
  MarketOverview,
  PositionItem,
  SupportResistanceLevel,
  TradeExecution,
  TradeSetup,
  TradeSignal,
} from "@/types";

const API_BASE = "/api/v1";

async function fetchJSON<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${url}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: response.statusText }));
    const detail = error.detail;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((d: { msg?: string }) => d.msg).filter(Boolean).join(", ")
          : "API request failed";
    throw new Error(message || "API request failed");
  }
  return response.json();
}

export const api = {
  getHealth: () => fetchJSON<{ status: string; market_open: boolean }>("/health"),

  getMarketOverview: () => fetchJSON<MarketOverview>("/market/options"),

  getActiveSetups: () => fetchJSON<TradeSetup[]>("/setups/active"),

  getPendingSetups: () => fetchJSON<TradeSetup[]>("/setups/pending"),

  getSignals: (activeOnly = false) =>
    fetchJSON<TradeSignal[]>(`/signals?active_only=${activeOnly}`),

  getChartOverlay: () => fetchJSON<ChartOverlay>("/trades/chart-overlay"),

  getExecutions: (sync = false) =>
    fetchJSON<TradeExecution[]>(`/orders?sync=${sync ? "true" : "false"}`),

  syncOrders: () =>
    fetchJSON<{
      synced: number;
      updated: TradeExecution[];
      rate_limited?: boolean;
      retry_after_seconds?: number;
    }>("/orders/sync", {
      method: "POST",
    }),

  getPositions: () => fetchJSON<PositionItem[]>("/orders/positions"),

  closePosition: (executionId: string) =>
    fetchJSON<{
      execution_id: string;
      order_id: string | null;
      status: string;
      order_type: string;
      price_type: string;
      option_symbol?: string;
      direction?: string;
      sandbox?: boolean;
    }>(`/orders/${executionId}/close`, {
      method: "POST",
      body: JSON.stringify({ confirmed: true }),
    }),

  exitAllPositions: (options?: { segment?: string; tag?: string }) =>
    fetchJSON<{
      status: string;
      order_ids: string[];
      total: number;
      success: number;
      error: number;
      sandbox?: boolean;
    }>("/orders/positions/exit-all", {
      method: "POST",
      body: JSON.stringify({
        confirmed: true,
        segment: options?.segment,
        tag: options?.tag,
      }),
    }),

  getSupportResistance: () => fetchJSON<SupportResistanceLevel[]>("/support-resistance"),

  getSettings: () => fetchJSON<AppSettings>("/settings"),

  getDashboardSummary: () => fetchJSON<DashboardSummary>("/dashboard/summary"),

  updateSettings: (settings: Partial<AppSettings>) =>
    fetchJSON<AppSettings>("/settings", {
      method: "PUT",
      body: JSON.stringify(settings),
    }),

  executeOrder: (
    signalId: string,
    options?: {
      lots?: number;
      quantity?: number;
      priceType?: "market" | "limit";
      limitPrice?: number;
    }
  ) =>
    fetchJSON<{
      execution_id: string;
      order_id: string | null;
      status: "open" | "completed" | "cancelled" | string;
      order_type: "buy" | "sell" | string;
      price_type: "limit" | "market" | string;
      target_price?: number;
      signal_id?: string;
      option_symbol?: string;
      direction?: string;
      lots?: number | null;
      lot_size?: number | null;
      sandbox?: boolean;
    }>("/orders/execute", {
      method: "POST",
      body: JSON.stringify({
        signal_id: signalId,
        lots: options?.lots,
        quantity: options?.quantity,
        price_type: options?.priceType ?? "market",
        limit_price: options?.limitPrice,
        confirmed: true,
      }),
    }),

  cancelOrder: (executionId: string, leg?: "buy" | "sell") =>
    fetchJSON<{
      execution_id: string;
      leg: string;
      order_id: string | null;
      status: "open" | "completed" | "cancelled" | string;
      order_type?: "buy" | "sell" | string;
      price_type?: "limit" | "market" | string;
      option_symbol?: string;
      direction?: string;
      sandbox?: boolean;
    }>(`/orders/${executionId}/cancel`, {
      method: "POST",
      body: JSON.stringify({ leg, confirmed: true }),
    }),

  convertOrderToMarket: (executionId: string, leg: "buy" | "sell") =>
    fetchJSON<{
      execution_id: string;
      leg: string;
      order_id: string | null;
      status: string;
      order_type: string;
      price_type: string;
      quantity: number;
      option_symbol?: string;
      direction?: string;
      sandbox?: boolean;
    }>(`/orders/${executionId}/convert-market`, {
      method: "POST",
      body: JSON.stringify({ leg, confirmed: true }),
    }),

  modifyOrder: (
    executionId: string,
    leg: "buy" | "sell",
    price: number,
    quantity?: number
  ) =>
    fetchJSON<{
      execution_id: string;
      leg: string;
      order_id: string | null;
      price: number;
      quantity: number;
      status: "open" | "completed" | "cancelled" | string;
      order_type?: "buy" | "sell" | string;
      price_type?: "limit" | "market" | "sl" | string;
      trigger_price?: number | null;
      target_price?: number | null;
      exit_role?: string | null;
      option_symbol?: string;
      direction?: string;
      sandbox?: boolean;
    }>(`/orders/${executionId}/modify`, {
      method: "POST",
      body: JSON.stringify({
        leg,
        price,
        quantity,
        confirmed: true,
      }),
    }),

  placeSellOrder: (
    executionId: string,
    options: {
      quantity?: number;
      priceType?: "market" | "limit";
      targetPrice?: number;
    }
  ) =>
    fetchJSON<{
      execution_id: string;
      sell_execution_id?: string | null;
      order_id: string | null;
      buy_order_id?: string | null;
      status: "open" | "completed" | "cancelled" | string;
      order_type: "buy" | "sell" | string;
      price_type: "limit" | "market" | string;
      target_price?: number | null;
      entry_price?: number;
      quantity?: number;
      sandbox?: boolean;
    }>(`/orders/${executionId}/sell`, {
      method: "POST",
      body: JSON.stringify({
        quantity: options.quantity,
        price_type: options.priceType ?? "market",
        target_price: options.targetPrice,
        confirmed: true,
      }),
    }),

  placeExitOrders: (
    executionId: string,
    options: { targetPrice: number; stopLossPrice: number }
  ) =>
    fetchJSON<{
      execution_id: string;
      target_price: number;
      stop_loss_price: number;
      target_order_id?: string | null;
      stop_loss_order_id?: string | null;
      entry_price?: number;
      status: string;
      quantity: number;
    }>(`/orders/${executionId}/exit`, {
      method: "POST",
      body: JSON.stringify({
        target_price: options.targetPrice,
        stop_loss_price: options.stopLossPrice,
        confirmed: true,
      }),
    }),

  executeBreakoutOrder: (payload: {
    direction: string;
    timeframe: string;
    setup_high: number;
    setup_low: number;
    breakout_price: number;
    setup_id?: string;
    lots?: number;
    quantity?: number;
    price_type?: "market" | "limit";
    limit_price?: number;
    instrument_key?: string;
    option_symbol?: string;
  }) =>
    fetchJSON<{
      execution_id: string;
      order_id: string | null;
      status: "open" | "completed" | "cancelled" | string;
      order_type: "buy" | "sell" | string;
      price_type: "limit" | "market" | string;
      target_price?: number;
      signal_id?: string;
      option_symbol?: string;
      direction?: string;
      lots?: number | null;
      lot_size?: number | null;
      sandbox?: boolean;
    }>("/orders/execute-breakout", {
      method: "POST",
      body: JSON.stringify({
        ...payload,
        price_type: payload.price_type ?? "market",
        confirmed: true,
      }),
    }),

  ignoreSignal: (signalId: string) =>
    fetchJSON<{ status: string }>(`/signals/${signalId}/ignore`, { method: "POST" }),

  getLogs: () => fetchJSON<{ logs: Array<{ timestamp: string; level: string; message: string }> }>("/logs"),
};
