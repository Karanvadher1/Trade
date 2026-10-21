import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_UPSTOX_REDIRECT_URI = "http://localhost:8000/upstox/callback"
DEFAULT_FRONTEND_URL = "http://localhost:5173"

# backend/app/config.py → project root is parents[2] (Trade/)
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_ENV_CANDIDATES = (
    _PROJECT_ROOT / ".env",
    Path.cwd() / ".env",
)
_ENV_FILES = tuple(str(p) for p in _ENV_CANDIDATES if p.is_file())


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILES or (".env",),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "NIFTY Trade Alert System"
    app_env: Literal["development", "staging", "production"] = "development"
    debug: bool = True
    secret_key: str = "change-me"
    encryption_key: str = "change-me"

    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    frontend_url: str = "http://localhost:5173"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    database_url: str = "postgresql+asyncpg://trade_user:trade_pass@localhost:5432/trade_db"

    # Upstox OAuth: API Key = client_id, API Secret = client_secret
    upstox_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("UPSTOX_API_KEY", "UPSTOX_CLIENT_ID"),
    )
    upstox_api_secret: str = Field(
        default="",
        validation_alias=AliasChoices("UPSTOX_API_SECRET", "UPSTOX_CLIENT_SECRET"),
    )
    upstox_redirect_uri: str = DEFAULT_UPSTOX_REDIRECT_URI
    upstox_access_token: str = ""
    upstox_refresh_token: str = ""
    # Paper trading: simulated orders only. Market data still uses live Upstox API when token is set.
    upstox_sandbox: bool = True
    sandbox_nifty_ltp: float = 25100.0  # Fallback LTP when no Upstox token (dev only)
    upstox_base_url: str = "https://api.upstox.com/v2"
    upstox_ws_url: str = "https://api.upstox.com/v3/feed/market-data-feed"
    default_user_email: str = "trader@local.dev"
    use_websocket_feed: bool = True
    use_portfolio_stream: bool = True
    # Upstox WS V3 mode: full includes marketOHLC (I1 1m + 1d day candles).
    upstox_ws_mode: Literal["ltpc", "full", "full_d30"] = "ltpc"

    telegram_bot_token: str = ""
    telegram_enabled: bool = False

    default_timeframe: str = "3m"
    default_ce_itm_depth: int = 1
    default_pe_itm_depth: int = 1
    default_signal_cooldown_seconds: int = 300
    default_order_cooldown_seconds: int = 60
    default_daily_max_trades: int = 5
    default_daily_loss_limit: float = 5000.0
    default_target_points: float = 15.0
    default_stop_loss_points: float = 15.0
    default_auto_execute_trades: bool = True
    default_lots: int = 1
    default_nifty_lot_size: int = 65
    # System-buy buffer after dual-confirm candle close (later of NIFTY + option
    # confirmation closes). Also caps the single miss-retry.
    auto_buy_retry_window_minutes: int = 3
    # NIFTY must stay on the breakout side and within this many points of the break.
    auto_buy_near_break_points: float = 50.0
    # Upstox product: D = NRML/delivery (carry forward), I = intraday MIS
    default_order_product: str = "D"

    nifty_symbol: str = "NIFTY"
    nifty_instrument_key: str = "NSE_INDEX|Nifty 50"
    strike_interval: int = 50
    market_open_time: str = "09:15"
    market_close_time: str = "15:30"
    # Option buys (auto + manual) are allowed only inside this window (IST).
    trade_start_time: str = "09:30"
    trade_end_time: str = "15:00"
    timezone: str = "Asia/Kolkata"

    sr_lookback_candles: int = 200
    sr_touch_tolerance_pct: float = 0.15
    sr_strong_touch_min: int = 3
    # Recompute S/R every N underlying bar closes (1 = every bar). Speeds live path.
    sr_recompute_every_bars: int = 3
    # Rolling in-memory candle window for strategy (avoids full DB reload each close).
    strategy_candle_buffer_size: int = 200

    # Versioned S/R engine (mountain / swing structure) — global 30m only
    sr_global_timeframe: str = "30m"
    sr_swing_left_bars: int = 2
    sr_swing_right_bars: int = 2
    sr_swing_min_move_points: float = 15.0
    sr_swing_min_candle_separation: int = 3
    sr_cluster_tolerance_points: float = 25.0
    # Breakout / breakdown gate for CE/PE entries
    sr_breakout_warning_distance_points: float = 20.0
    sr_minimum_warning_distance_points: float = 10.0
    # Min gap from NIFTY setup completion to target-side S/R
    # (CE: resistance above setup_high, PE: support below setup_low)
    sr_min_setup_sr_gap_points: float = 40.0
    # Max distance to setup-side S/R: CE near support, PE near resistance
    sr_max_favorable_sr_gap_points: float = 40.0
    sr_confirmation_timeframe: str = "5m"
    sr_confirmation_duration_minutes: int = 5
    sr_require_close_confirmation: bool = True
    sr_gate_enabled: bool = True

    # --- 15m live Support/Resistance (parallel to monthly 30m global) ---
    sr15m_enabled: bool = True
    sr15m_swing_left_bars: int = 3
    sr15m_swing_right_bars: int = 3
    sr15m_lookback_candles: int = 800
    sr15m_atr_period: int = 14
    sr15m_atr_tolerance_mult: float = 0.45
    # If set (>0), overrides ATR-based cluster tolerance with fixed NIFTY points.
    sr15m_fixed_tolerance_points: float | None = None
    # Post-detection zone merge: merge_threshold = max(25, ATR(15m) * mult).
    # Wider so overlapping / nearby noisy candidates collapse into one zone.
    sr15m_atr_merge_mult: float = 0.85
    # If set (>0), overrides ATR-based zone-merge threshold with fixed NIFTY points.
    sr15m_fixed_merge_points: float | None = None
    sr15m_min_touches: int = 2
    sr15m_min_strength: float = 15.0
    sr15m_breakout_buffer_atr_mult: float = 0.10
    sr15m_breakout_buffer_points: float | None = None
    sr15m_breakout_confirmation_candles: int = 1
    sr15m_enable_flip: bool = True
    sr15m_max_levels_per_side: int = 3

    scheduler_enabled: bool = True
    log_level: str = "INFO"

    # ML data gathering — spike detection (observation only, not used for trade decisions)
    ml_spike_enabled: bool = True
    ml_spike_nifty_points: float = 10.0  # NIFTY pts move within window
    ml_spike_nifty_window_sec: float = 3.0
    ml_spike_option_pct: float = 2.0  # option % move within window
    ml_spike_option_points: float = 3.0  # or absolute premium pts
    ml_spike_option_window_sec: float = 3.0
    ml_spike_cooldown_sec: float = 15.0  # min seconds between events per instrument

    # ML success predictor (0–1). Gate stays off until enough labeled data + train.
    ml_scoring_enabled: bool = True
    ml_gate_enabled: bool = False  # when True, auto-buy can require score ≥ threshold
    ml_gate_threshold: float = 0.7

    # --- Consolidation Scanner (isolated equity module) ---
    consolidation_enabled: bool = True
    consolidation_default_timeframe: str = "15m"
    consolidation_lookback_candles: int = 40
    consolidation_atr_period: int = 14
    consolidation_minimum_score: float = 70.0
    consolidation_min_support_touches: int = 2
    consolidation_min_resistance_touches: int = 2
    consolidation_min_duration_candles: int = 8
    consolidation_scan_batch_size: int = 25
    consolidation_candle_pause_ms: int = 350
    consolidation_fundamentals_refresh_days: int = 90
    consolidation_universe_sync_hour: int = 8
    consolidation_scan_interval_minutes: int = 5


def resolve_frontend_url(settings: Settings | None = None) -> str:
    """Docker frontend is on port 3000. Ignore stale 5173 from old containers."""
    env_url = (os.environ.get("FRONTEND_URL") or "").strip().rstrip("/")
    if env_url in ("http://localhost:5173", "http://127.0.0.1:5173"):
        return DEFAULT_FRONTEND_URL
    if env_url:
        return env_url
    return DEFAULT_FRONTEND_URL


def resolve_upstox_redirect_uri(settings: Settings | None = None) -> str:
    """Always prefer explicit env var — avoids stale pydantic cache / old defaults."""
    env_uri = os.environ.get("UPSTOX_REDIRECT_URI") or os.environ.get("REDIRECT_URI")
    if env_uri:
        return env_uri.strip()
    if settings:
        return settings.upstox_redirect_uri
    return get_settings().upstox_redirect_uri


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    # Ensure redirect URI from env wins even if field parsing missed it
    env_uri = os.environ.get("UPSTOX_REDIRECT_URI") or os.environ.get("REDIRECT_URI")
    if env_uri:
        object.__setattr__(settings, "upstox_redirect_uri", env_uri.strip())
    env_frontend = os.environ.get("FRONTEND_URL")
    if env_frontend:
        object.__setattr__(settings, "frontend_url", env_frontend.strip().rstrip("/"))
    return settings
