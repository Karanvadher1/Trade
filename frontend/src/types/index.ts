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

export interface TradeSetup {
  id: string;
  direction: string;
  asset_type: string;
  symbol: string;
  timeframe: string;
  setup_high: number;
  setup_low: number;
  status: string;
  detected_at: string;
  confirmed_at?: string | null;
  candle_count?: number | null;
}

export interface TradeSignal {
  id: string;
  direction: string;
  timeframe: string;
  nifty_value: number;
  option_symbol: string;
  instrument_key: string;
  option_premium: number;
  entry_price: number;
  status: string;
  triggered_at: string;
  signal_strength?: number | null;
  user_action?: string | null;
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
  strength: number;
  volume_score: number;
  touch_count?: number | null;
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
