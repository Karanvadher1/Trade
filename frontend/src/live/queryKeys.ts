/** Trading/dashboard React Query keys — separate from live WS price store. */
export const TRADING_QUERY_KEYS = [
  "dashboard-summary",
  "executions",
  "positions",
  "chart-trade-overlay",
] as const;

export const STRATEGY_QUERY_KEYS = [
  "setups-active",
  "setups-pending",
  "signals",
] as const;
