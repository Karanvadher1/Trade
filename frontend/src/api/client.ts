import type {
  AppSettings,
  ChartOverlay,
  DashboardSummary,
  MarketOverview,
  OptionChainGrid,
  SupportResistanceLevel,
  TradeExecution,
} from "@/types";

const API_BASE = "/api/v1";

async function fetchJSON<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${url}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: response.statusText }));
    throw new Error(formatApiErrorDetail(error, response.statusText));
  }
  return response.json();
}

function formatApiErrorDetail(error: unknown, fallback: string): string {
  if (!error || typeof error !== "object") {
    return fallback || "Request failed";
  }
  const detail = (error as { detail?: unknown }).detail;
  if (typeof detail === "string" && detail.trim()) {
    return detail.trim();
  }
  if (Array.isArray(detail)) {
    const joined = detail
      .map((d) => {
        if (typeof d === "string") return d;
        if (d && typeof d === "object") {
          const row = d as { msg?: string; message?: string };
          return row.msg || row.message || "";
        }
        return "";
      })
      .filter(Boolean)
      .join(", ");
    if (joined) return joined;
  }
  if (detail && typeof detail === "object") {
    const row = detail as { msg?: string; message?: string };
    if (typeof row.msg === "string" && row.msg.trim()) return row.msg.trim();
    if (typeof row.message === "string" && row.message.trim()) return row.message.trim();
  }
  const message = (error as { message?: unknown }).message;
  if (typeof message === "string" && message.trim()) {
    return message.trim();
  }
  return fallback || "Request failed";
}

export const api = {
  getMarketOverview: () => fetchJSON<MarketOverview>("/market/options"),

  getOptionChain: (depth = 4) =>
    fetchJSON<OptionChainGrid>(`/market/option-chain?depth=${depth}`),

  getChartOverlay: () => fetchJSON<ChartOverlay>("/trades/chart-overlay"),

  syncOrders: () =>
    fetchJSON<{
      synced: number;
      updated: TradeExecution[];
      rate_limited?: boolean;
      retry_after_seconds?: number;
    }>("/orders/sync", {
      method: "POST",
    }),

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

  getSupportResistance: (params?: { as_of?: string; scope?: string }) => {
    const q = new URLSearchParams();
    if (params?.as_of) q.set("as_of", params.as_of);
    if (params?.scope) q.set("scope", params.scope);
    const qs = q.toString();
    return fetchJSON<SupportResistanceLevel[]>(
      `/support-resistance${qs ? `?${qs}` : ""}`
    );
  },

  /** 15m-calculated S/R — same levels on every chart timeframe. */
  getSupportResistance15mLevels: (params?: { force_refresh?: boolean }) => {
    const q = new URLSearchParams();
    if (params?.force_refresh) q.set("force_refresh", "true");
    const qs = q.toString();
    return fetchJSON<SupportResistanceLevel[]>(
      `/support-resistance/15m/levels${qs ? `?${qs}` : ""}`
    );
  },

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

  getConsolidationFilters: () =>
    fetchJSON<import("@/types").ConsolidationFiltersMeta>("/consolidation/filters"),

  getConsolidationStocks: (params: Record<string, string | number | boolean | undefined>) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v === undefined || v === null || v === "") return;
      qs.set(k, String(v));
    });
    const q = qs.toString();
    return fetchJSON<import("@/types").ConsolidationListResponse>(
      `/consolidation/stocks${q ? `?${q}` : ""}`
    );
  },

  getConsolidationStock: (equityId: string, timeframe?: string) => {
    const qs = timeframe ? `?timeframe=${encodeURIComponent(timeframe)}` : "";
    return fetchJSON<import("@/types").ConsolidationStock>(
      `/consolidation/stocks/${equityId}${qs}`
    );
  },

  getConsolidationChart: (equityId: string, timeframe: string, limit = 120) =>
    fetchJSON<import("@/types").ConsolidationChartResponse>(
      `/consolidation/stocks/${equityId}/chart?timeframe=${encodeURIComponent(timeframe)}&limit=${limit}`
    ),

  getConsolidationQuote: (equityId: string) =>
    fetchJSON<{
      instrument_key: string;
      ltp: number;
      open: number;
      high: number;
      low: number;
      close: number;
      volume: number;
      timestamp?: string | null;
    }>(`/consolidation/stocks/${equityId}/quote`),

  getConsolidationTradeInfo: (equityId: string, force = false) =>
    fetchJSON<import("@/types").ConsolidationTradeInfo>(
      `/consolidation/stocks/${equityId}/trade-info${force ? "?force=true" : ""}`
    ),

  syncConsolidationUniverse: () =>
    fetchJSON<{ upserted: number; deactivated: number; active: number }>(
      "/consolidation/sync-universe",
      { method: "POST" }
    ),

  runConsolidationScan: (timeframe?: string, batchSize?: number) => {
    const qs = new URLSearchParams();
    if (timeframe) qs.set("timeframe", timeframe);
    if (batchSize) qs.set("batch_size", String(batchSize));
    const q = qs.toString();
    return fetchJSON<{ scanned: number; consolidating: number; errors: number; timeframe: string }>(
      `/consolidation/scan${q ? `?${q}` : ""}`,
      { method: "POST" }
    );
  },

  getChartPatternsMeta: () =>
    fetchJSON<import("@/types").ChartPatternsMeta>("/chart-patterns/patterns"),

  getPatternResults: (params: Record<string, string | number | boolean | undefined>) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v === undefined || v === null || v === "") return;
      qs.set(k, String(v));
    });
    const q = qs.toString();
    return fetchJSON<import("@/types").PatternResultsResponse>(
      `/chart-patterns/results${q ? `?${q}` : ""}`
    );
  },

  getWishlists: () =>
    fetchJSON<{ data: import("@/types").Wishlist[] }>("/wishlists"),

  createWishlist: (name: string) =>
    fetchJSON<import("@/types").Wishlist>("/wishlists", {
      method: "POST",
      body: JSON.stringify({ name }),
    }),

  renameWishlist: (id: string, name: string) =>
    fetchJSON<{ id: string; name: string }>(`/wishlists/${id}`, {
      method: "PUT",
      body: JSON.stringify({ name }),
    }),

  deleteWishlist: (id: string) =>
    fetchJSON<{ status: string }>(`/wishlists/${id}`, { method: "DELETE" }),

  getWishlistStocks: (wishlistId: string) =>
    fetchJSON<{ data: import("@/types").WishlistStock[]; wishlist_id: string }>(
      `/wishlists/${wishlistId}/stocks`
    ),

  addWishlistStock: (wishlistId: string, equityId: string) =>
    fetchJSON<import("@/types").WishlistStock>(`/wishlists/${wishlistId}/stocks`, {
      method: "POST",
      body: JSON.stringify({ equity_id: equityId }),
    }),

  removeWishlistStock: (wishlistId: string, equityId: string) =>
    fetchJSON<{ status: string }>(`/wishlists/${wishlistId}/stocks/${equityId}`, {
      method: "DELETE",
    }),
};
