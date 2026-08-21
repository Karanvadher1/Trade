"""Live market data pipeline — prices, chart ticks, options.

Keep order sync, dashboard UI, and strategy side-effects out of this package.
Trading lifecycle lives in app.services.order_* and app.live.trading_broadcast.
"""
