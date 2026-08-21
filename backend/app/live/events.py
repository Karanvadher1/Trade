"""WebSocket event names — market live vs trading."""

from __future__ import annotations

# Internal monitor → broadcast mapping (market monitor callbacks)
MONITOR_MARKET_EVENTS = frozenset(
    {
        "market_update",
        "candle_close",
        "chart_candle",
        "chart_tick",
        "option_tick",
        "chart_refresh",
        "auth_lost",
    }
)

MONITOR_STRATEGY_EVENTS = frozenset({"trade_setup", "trade_signal"})

# Client-facing /ws/market event names (prices + chart + strategy overlays)
MARKET_WS_LIVE_EVENTS = frozenset(
    {
        "nifty_tick",
        "candle_close",
        "chart_candle",
        "chart_tick",
        "option_tick",
        "chart_refresh",
        "auth_lost",
        "trade_setup",
        "trade_signal",
    }
)

# /ws/alerts — orders, portfolio (never mixed into chart tick path)
ALERTS_WS_TRADING_EVENTS = frozenset(
    {
        "order_executed",
        "order_update",
        "portfolio_update",
        "signal_triggered",
        "breakout_confirmed",
    }
)
