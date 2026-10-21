export interface BuyChecklistItem {
  id: string;
  label: string;
  done: boolean;
  detail?: string | null;
}

export interface ChartSetupOverlay {
  id: string;
  direction: string;
  asset_type: string;
  symbol: string;
  timeframe: string;
  setup_high: number;
  setup_low: number;
  breakout_price: number;
  status: string;
  detected_at: string;
  confirmed_at?: string | null;
  breakout_at?: string | null;
  setup_start_time?: number | null;
  setup_end_time?: number | null;
  buy_checklist?: BuyChecklistItem[];
}

export interface ChartSignalOverlay {
  id: string;
  direction: string;
  timeframe: string;
  nifty_value: number;
  option_symbol: string;
  instrument_key: string;
  option_premium: number;
  entry_price: number;
  breakout_price?: number | null;
  status: string;
  triggered_at: string;
  target_points?: number | null;
  target_price?: number | null;
  buy_checklist?: BuyChecklistItem[];
}

export interface ChartOverlay {
  timeframe: string;
  target_points: number;
  setups: ChartSetupOverlay[];
  signals: ChartSignalOverlay[];
}

export interface MarketOverview {
  nifty: { ltp: number; high: number; low: number };
  ce_option: {
    option_symbol: string;
    instrument_key: string;
    premium: number;
    strike_price: number;
    lot_size?: number;
  };
  pe_option: {
    option_symbol: string;
    instrument_key: string;
    premium: number;
    strike_price: number;
    lot_size?: number;
  };
}

export interface OptionChainLeg {
  instrument_key: string;
  option_symbol: string;
  option_type: string;
  strike_price: number;
  premium: number;
  lot_size: number;
  moneyness: "itm" | "otm";
}

export interface OptionChainRow {
  strike: number;
  ce: OptionChainLeg | null;
  pe: OptionChainLeg | null;
}

export interface OptionChainGrid {
  nifty_ltp: number;
  depth: number;
  expiry: string | null;
  /** Strikes below NIFTY spot (lower strikes — shown above the spot divider). */
  below_spot: OptionChainRow[];
  /** Strikes above NIFTY spot (higher strikes — shown below the spot divider). */
  above_spot: OptionChainRow[];
}

export interface AlertPayload {
  /** Default "signal". "system_buy" = auto-trade placed an option buy. */
  kind?: "signal" | "system_buy";
  signal_id: string;
  direction: string;
  timeframe: string;
  nifty_value: number;
  option_symbol: string;
  option_premium: number;
  entry_price: number;
  signal_strength: number;
  nearest_support: number;
  nearest_resistance: number;
  triggered_at: string;
  execution_id?: string;
  quantity?: number;
  lots?: number | null;
  status?: string;
  trade_origin?: "system" | "manual" | string | null;
}

export interface SupportResistanceLevel {
  level_type: string;
  price: number;
  strength?: number;
  volume_score: number;
  touch_count?: number | null;
  scope?: "global" | "local" | string;
  label?: string | null;
  source_data_timeframe?: string | null;
  calculation_version?: string | null;
  active_from?: string | null;
  active_until?: string | null;
}

export interface TradeExecution {
  id: string;
  signal_id: string;
  order_id: string | null;
  buy_order_id?: string | null;
  parent_execution_id?: string | null;
  can_place_sell?: boolean;
  instrument_key: string;
  option_symbol?: string | null;
  direction?: string | null;
  quantity: number;
  remaining_quantity?: number | null;
  lots?: number | null;
  lot_size?: number | null;
  price: number | null;
  entry_price?: number | null;
  /** Table 1 — price we sent (limit / market ref). */
  intent_price?: number | null;
  /** Table 2 — Upstox average fill (source of truth for positions). */
  broker_avg_price?: number | null;
  price_source?: "broker" | "intent" | "legacy" | string | null;
  app_order_tag?: string | null;
  target_price?: number | null;
  trigger_price?: number | null;
  exit_role?: "target" | "sl" | string | null;
  price_type: "limit" | "market" | "sl" | string;
  order_type: "buy" | "sell" | string;
  status: "open" | "completed" | "cancelled" | "failed" | string;
  executed_at: string;
  pnl: number | null;
  sandbox?: boolean;
  current_ltp?: number | null;
  status_detail?: string | null;
  trade_origin?: "system" | "manual" | string | null;
  /** Linked NIFTY setup id — blocks rebuy of the same breakout after Target/SL. */
  nifty_setup_id?: string | null;
  /** NIFTY setup confirmation time for breakout-event identity. */
  nifty_confirmed_at?: string | null;
}

export interface PositionItem {
  instrument_key: string;
  trading_symbol: string;
  product: string;
  quantity: number;
  average_price?: number | null;
  pnl?: number | null;
  exchange?: string;
  execution_id?: string | null;
  option_symbol?: string | null;
  direction?: string | null;
  current_ltp?: number | null;
}

export interface AppSettings {
  timeframe: string;
  ce_itm_depth: number;
  pe_itm_depth: number;
  daily_max_trades: number;
  daily_loss_limit: number;
  signal_cooldown_seconds: number;
  market_open_time: string;
  market_close_time: string;
  target_points?: number;
  stop_loss_points?: number;
  /** Min NIFTY pts to target-side S/R (CE→resistance above, PE→support below). */
  sr_min_setup_sr_gap_points?: number;
  /** Max NIFTY pts to setup-side S/R (CE near support, PE near resistance). */
  sr_max_favorable_sr_gap_points?: number;
  auto_execute_trades?: boolean;
  paper_trading?: boolean;
  default_lots?: number;
  nifty_lot_size?: number;
  filters_enabled?: Record<string, boolean>;
  telegram_chat_id?: string | null;
  notification_channels?: string[];
}

export interface AccountDaySummary {
  opening_equity: number | null;
  today_pnl: number | null;
  current_equity?: number | null;
  source?: string;
}

export interface DashboardSummary {
  timeframe: string;
  target_points: number;
  market_open: boolean;
  authenticated: boolean;
  market: MarketOverview | null;
  overlay: ChartOverlay | null;
  executions: TradeExecution[];
  positions: PositionItem[];
  today_stats: {
    completed: number;
    cancelled: number;
    pnl: number | null;
  };
  account_day: AccountDaySummary;
}

export type ConsolidationFreshness = "LIVE" | "RECENT" | "STALE" | "UNAVAILABLE";

export interface ConsolidationStock {
  id: string;
  equity_id: string;
  symbol: string;
  company_name: string | null;
  instrument_key: string;
  isin?: string | null;
  timeframe: string;
  is_consolidating: boolean;
  score: number;
  range_high: number | null;
  range_low: number | null;
  range_width_percent: number | null;
  support: number | null;
  resistance: number | null;
  support_touches?: number;
  resistance_touches?: number;
  atr?: number | null;
  atr_compression?: number | null;
  trend_slope?: number | null;
  duration_candles: number;
  duration_minutes: number;
  current_price: number | null;
  market_cap: number | null;
  market_cap_category: string;
  market_cap_display?: string | null;
  avg_volume?: number | null;
  traded_value?: number | null;
  pressure?: string | null;
  candle_timestamp?: string | null;
  detected_at: string | null;
  freshness: ConsolidationFreshness;
  status: string;
  details?: Record<string, unknown> | null;
}

export interface ConsolidationTradeInfo {
  symbol: string;
  traded_volume: number | null;
  traded_volume_lakhs: number | null;
  traded_value: number | null;
  traded_value_cr: number | null;
  total_market_cap: number | null;
  total_market_cap_cr: number | null;
  free_float_market_cap: number | null;
  free_float_market_cap_cr: number | null;
  impact_cost: number | null;
  face_value: number | null;
  applicable_margin_rate: number | null;
  delivery_to_traded_qty_pct: number | null;
  issued_size?: number | null;
  last_price?: number | null;
  fetched_at: string;
  stale?: boolean;
  error?: string;
}

export interface ConsolidationListResponse {
  data: ConsolidationStock[];
  page: number;
  per_page: number;
  total: number;
}

export interface ConsolidationFiltersMeta {
  timeframes: string[];
  default_timeframe: string;
  score_presets: number[];
  minimum_score: number;
  market_cap_categories: { name: string; min_inr: number | null; max_inr: number | null }[];
  duration_presets_minutes: number[];
  sort_fields: string[];
  pressure_options: string[];
  per_page_options: number[];
}

export interface ConsolidationChartCandle {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface ConsolidationChartResponse {
  symbol: string;
  company_name: string | null;
  instrument_key: string;
  timeframe: string;
  candles: ConsolidationChartCandle[];
  overlay: {
    support: number | null;
    resistance: number | null;
    range_high: number | null;
    range_low: number | null;
    current_price: number | null;
    score: number | null;
  };
  detail: ConsolidationStock | null;
  fetched_at: string;
}

// --- Chart Patterns / Wishlists ---

export type MarketCapOperator = "any" | "gt" | "lt" | "gte" | "lte" | "between";

export interface MarketCapPreset {
  key: string;
  label: string;
  op: MarketCapOperator;
  /** Threshold in ₹ Cr (for gt/lt/gte/lte). */
  value_cr?: number | null;
  min_cr?: number | null;
  max_cr?: number | null;
}

export interface ChartPatternMeta {
  key: string;
  name: string;
  description: string;
  supported_timeframes: string[];
  is_active: boolean;
}

export interface ChartPatternsMeta {
  patterns: ChartPatternMeta[];
  default_pattern: string;
  timeframes: string[];
  default_timeframe: string;
  market_cap_operators: { key: MarketCapOperator; label: string }[];
  market_cap_presets: MarketCapPreset[];
  market_cap_unit: string;
  per_page_options: number[];
}

export interface PatternResultStock extends ConsolidationStock {
  pattern_key?: string;
  pattern_name?: string;
  level_distance?: number | null;
  in_wishlist?: boolean;
  wishlist_ids?: string[];
}

export interface PatternResultsResponse {
  data: PatternResultStock[];
  page: number;
  per_page: number;
  total: number;
  pattern?: string;
  timeframe?: string;
  market_cap_op?: MarketCapOperator;
}

export interface Wishlist {
  id: string;
  name: string;
  sort_order: number;
  stock_count: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface WishlistStock {
  id: string;
  wishlist_id: string;
  equity_id: string;
  symbol: string | null;
  company_name: string | null;
  instrument_key: string | null;
  sort_order: number;
  created_at: string | null;
  wishlist_name?: string;
}

