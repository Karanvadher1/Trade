from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class SettingsResponse(BaseModel):
    timeframe: str = "3m"
    ce_itm_depth: int = 1
    pe_itm_depth: int = 1
    daily_max_trades: int = 5
    daily_loss_limit: float = 5000.0
    signal_cooldown_seconds: int = 300
    market_open_time: str = "09:15"
    market_close_time: str = "15:30"
    target_points: float | None = None
    stop_loss_points: float | None = None
    sr_min_setup_sr_gap_points: float | None = None
    sr_max_favorable_sr_gap_points: float | None = None
    auto_execute_trades: bool | None = None
    paper_trading: bool | None = None
    default_lots: int = 1
    nifty_lot_size: int = 65
    filters_enabled: dict[str, bool] = Field(default_factory=dict)
    telegram_chat_id: str | None = None
    notification_channels: list[str] = Field(default_factory=lambda: ["browser", "desktop"])


class SettingsUpdate(BaseModel):
    timeframe: str | None = None
    ce_itm_depth: int | None = None
    pe_itm_depth: int | None = None
    daily_max_trades: int | None = None
    daily_loss_limit: float | None = None
    signal_cooldown_seconds: int | None = None
    market_open_time: str | None = None
    market_close_time: str | None = None
    target_points: float | None = None
    stop_loss_points: float | None = None
    sr_min_setup_sr_gap_points: float | None = None
    sr_max_favorable_sr_gap_points: float | None = None
    auto_execute_trades: bool | None = None
    paper_trading: bool | None = None
    default_lots: int | None = None
    filters_enabled: dict[str, bool] | None = None
    telegram_chat_id: str | None = None
    notification_channels: list[str] | None = None


class MarketQuoteResponse(BaseModel):
    symbol: str
    ltp: float
    open: float
    high: float
    low: float
    close: float
    volume: int
    timestamp: datetime


class OptionInfoResponse(BaseModel):
    instrument_key: str
    option_symbol: str
    option_type: str
    strike_price: float
    premium: float
    lot_size: int = 65


class MarketOverviewResponse(BaseModel):
    nifty: MarketQuoteResponse
    ce_option: OptionInfoResponse
    pe_option: OptionInfoResponse


class OptionChainLegResponse(BaseModel):
    instrument_key: str
    option_symbol: str
    option_type: str
    strike_price: float
    premium: float
    lot_size: int = 65
    moneyness: Literal["itm", "otm"]


class OptionChainRowResponse(BaseModel):
    strike: float
    ce: OptionChainLegResponse | None = None
    pe: OptionChainLegResponse | None = None


class OptionChainGridResponse(BaseModel):
    nifty_ltp: float
    depth: int
    expiry: str | None = None
    below_spot: list[OptionChainRowResponse]
    above_spot: list[OptionChainRowResponse]


class SetupResponse(BaseModel):
    id: UUID
    direction: str
    asset_type: str
    symbol: str
    timeframe: str
    setup_high: float
    setup_low: float
    candle_count: int
    status: str
    detected_at: datetime


class SignalResponse(BaseModel):
    id: UUID
    direction: str
    timeframe: str
    nifty_value: float
    option_symbol: str
    instrument_key: str
    option_premium: float
    entry_price: float
    target_price: float | None = None
    target_points: float | None = None
    breakout_price: float | None = None
    nearest_support: float
    nearest_resistance: float
    signal_strength: float
    status: str
    triggered_at: datetime
    user_action: str | None = None


class BuyChecklistItem(BaseModel):
    id: str
    label: str
    done: bool
    detail: str | None = None


class ChartSetupOverlay(BaseModel):
    id: UUID
    direction: str
    asset_type: str
    symbol: str
    timeframe: str
    setup_high: float
    setup_low: float
    breakout_price: float
    setup_start_time: int | None = None
    setup_end_time: int | None = None
    status: str
    detected_at: datetime
    confirmed_at: datetime | None = None
    breakout_at: datetime | None = None
    buy_checklist: list[BuyChecklistItem] = Field(default_factory=list)


class ChartSignalOverlay(BaseModel):
    id: UUID
    direction: str
    timeframe: str
    nifty_value: float
    option_symbol: str
    instrument_key: str
    option_premium: float
    entry_price: float
    target_price: float
    target_points: float
    breakout_price: float | None = None
    nearest_support: float
    nearest_resistance: float
    signal_strength: float
    status: str
    triggered_at: datetime
    user_action: str | None = None
    buy_checklist: list[BuyChecklistItem] = Field(default_factory=list)


class ChartOverlayResponse(BaseModel):
    timeframe: str | None = None
    target_points: float
    setups: list[ChartSetupOverlay]
    signals: list[ChartSignalOverlay]


class OrderExecuteRequest(BaseModel):
    signal_id: UUID
    lots: int | None = Field(default=None, ge=1, le=100, description="Number of lots")
    quantity: int | None = Field(
        default=None,
        ge=1,
        le=10000,
        description="Raw Upstox units (optional override)",
    )
    price_type: Literal["market", "limit"] = "market"
    limit_price: float | None = Field(
        default=None,
        gt=0,
        description="Limit price when price_type is limit",
    )
    confirmed: bool = Field(description="Must be true for order execution")

    @model_validator(mode="before")
    @classmethod
    def default_lots_if_missing(cls, data: object) -> object:
        if isinstance(data, dict) and data.get("lots") is None and data.get("quantity") is None:
            data = {**data, "lots": 1}
        return data


class OrderExecuteResponse(BaseModel):
    execution_id: str
    order_id: str | None
    status: str = Field(description="open, completed, cancelled, or failed")
    order_type: str = Field(description="buy or sell")
    price_type: str = Field(default="market", description="limit or market")
    instrument_key: str
    quantity: int
    lots: int | None = None
    lot_size: int | None = None
    price: float | None = None
    target_price: float | None = None
    signal_id: str | None = None
    option_symbol: str | None = None
    direction: str | None = None
    sandbox: bool = False


class BreakoutOrderRequest(BaseModel):
    direction: str = Field(description="CE or PE")
    timeframe: str
    setup_high: float
    setup_low: float
    breakout_price: float
    setup_id: UUID | None = None
    lots: int | None = Field(default=None, ge=1, le=100)
    quantity: int | None = Field(default=None, ge=1, le=10000)
    price_type: Literal["market", "limit"] = "market"
    limit_price: float | None = Field(
        default=None,
        gt=0,
        description="Limit price when price_type is limit",
    )
    instrument_key: str | None = Field(default=None, description="Specific option instrument key")
    option_symbol: str | None = Field(default=None, description="Specific option symbol")
    confirmed: bool = Field(description="Must be true for order execution")

    @model_validator(mode="before")
    @classmethod
    def default_lots_if_missing(cls, data: object) -> object:
        if isinstance(data, dict) and data.get("lots") is None and data.get("quantity") is None:
            data = {**data, "lots": 1}
        return data


class SellOrderRequest(BaseModel):
    target_price: float | None = Field(
        default=None,
        gt=0,
        description="Sell limit price (required when price_type is limit)",
    )
    quantity: int | None = Field(
        default=None,
        ge=1,
        le=10000,
        description="Units to sell (defaults to remaining position qty)",
    )
    price_type: Literal["market", "limit"] = "market"
    confirmed: bool = Field(description="Must be true to place sell order")

    @model_validator(mode="after")
    def validate_sell_price(self) -> "SellOrderRequest":
        if self.price_type == "limit" and self.target_price is None:
            raise ValueError("target_price is required for limit sell orders")
        return self


class SellOrderResponse(BaseModel):
    execution_id: str
    sell_execution_id: str | None = None
    order_id: str | None = None
    buy_order_id: str | None = None
    status: str
    order_type: str = "sell"
    price_type: str = "market"
    target_price: float | None = None
    entry_price: float | None = None
    quantity: int
    option_symbol: str | None = None
    direction: str | None = None
    sandbox: bool = False


class ExitOrdersRequest(BaseModel):
    target_price: float = Field(gt=0, description="Target limit sell price")
    stop_loss_price: float = Field(gt=0, description="Stop loss trigger price")
    confirmed: bool = Field(description="Must be true to place exit orders")


class ExitOrdersResponse(BaseModel):
    execution_id: str
    order_id: str | None = None
    status: str
    order_type: str = "buy"
    target_price: float
    stop_loss_price: float
    entry_price: float | None = None
    target_order_id: str | None = None
    stop_loss_order_id: str | None = None
    quantity: int
    option_symbol: str | None = None
    direction: str | None = None
    sandbox: bool = False


class ModifyOrderRequest(BaseModel):
    leg: str = Field(description="buy or sell — which pending leg to modify")
    price: float = Field(gt=0, description="New limit price")
    quantity: int | None = Field(default=None, ge=1, le=100)
    confirmed: bool = Field(description="Must be true to modify order")


class ConvertMarketRequest(BaseModel):
    leg: str = Field(description="buy or sell — pending leg to convert to market")
    confirmed: bool = Field(description="Must be true to convert order")


class ConvertMarketResponse(BaseModel):
    execution_id: str
    leg: str
    order_id: str | None = None
    status: str
    order_type: str
    price_type: str = "market"
    quantity: int
    option_symbol: str | None = None
    direction: str | None = None
    sandbox: bool = False


class ModifyOrderResponse(BaseModel):
    execution_id: str
    leg: str
    order_id: str | None = None
    price: float
    quantity: int
    status: str = Field(description="open, completed, cancelled, or failed")
    order_type: str | None = None
    price_type: str = "limit"
    trigger_price: float | None = None
    target_price: float | None = None
    exit_role: str | None = None
    option_symbol: str | None = None
    direction: str | None = None
    sandbox: bool = False


class CancelOrderRequest(BaseModel):
    leg: str | None = Field(
        default=None,
        description="buy or sell — inferred from phase if omitted",
    )
    confirmed: bool = Field(description="Must be true to cancel order")


class CancelOrderResponse(BaseModel):
    execution_id: str
    leg: str
    order_id: str | None = None
    status: str = Field(description="open, completed, cancelled, or failed")
    order_type: str | None = None
    price_type: str = "limit"
    option_symbol: str | None = None
    direction: str | None = None
    sandbox: bool = False


class ExecutionListItem(BaseModel):
    id: str
    signal_id: str | None = None
    order_id: str | None
    buy_order_id: str | None = None
    parent_execution_id: str | None = None
    can_place_sell: bool = False
    instrument_key: str
    option_symbol: str | None = None
    direction: str | None = None
    quantity: int
    remaining_quantity: int | None = Field(
        default=None,
        description="Units still available to sell after partial exits",
    )
    lots: int | None = None
    lot_size: int | None = None
    price: float | None = None
    entry_price: float | None = None
    intent_price: float | None = Field(
        default=None,
        description="Table 1 — price we sent to the broker (limit/market ref)",
    )
    broker_avg_price: float | None = Field(
        default=None,
        description="Table 2 — Upstox average fill price (source of truth for positions)",
    )
    price_source: str | None = Field(
        default=None,
        description="broker | intent | legacy — which table drove display prices",
    )
    app_order_tag: str | None = Field(
        default=None,
        description="Bridge tag linking app_orders → broker_orders",
    )
    target_price: float | None = None
    trigger_price: float | None = Field(
        default=None,
        description="SL trigger price when price_type is sl",
    )
    exit_role: str | None = Field(
        default=None,
        description="target | sl for auto/manual exit child sells",
    )
    price_type: str = Field(description="limit, market, or sl")
    order_type: str = Field(description="buy or sell")
    status: str = Field(description="open, completed, cancelled, or failed")
    executed_at: datetime
    pnl: float | None = None
    sandbox: bool = False
    current_ltp: float | None = None
    trade_origin: str | None = Field(
        default=None,
        description="system = auto strategy trade, manual = user-placed",
    )
    status_detail: str | None = Field(
        default=None,
        description="Human-readable broker / phase message",
    )
    nifty_setup_id: str | None = Field(
        default=None,
        description="Linked NIFTY setup id (same breakout must not rebuy after Target/SL)",
    )
    nifty_confirmed_at: datetime | None = Field(
        default=None,
        description="NIFTY setup confirmation time for breakout-event identity",
    )


class OrderSyncResponse(BaseModel):
    synced: int
    updated: list[ExecutionListItem]
    rate_limited: bool = False
    retry_after_seconds: int = 0


class PositionItem(BaseModel):
    instrument_key: str
    trading_symbol: str = ""
    product: str = "D"
    quantity: int = 0
    average_price: float | None = None
    pnl: float | None = None
    exchange: str = ""
    execution_id: str | None = None
    option_symbol: str | None = None
    direction: str | None = None
    current_ltp: float | None = None


class ClosePositionRequest(BaseModel):
    confirmed: bool = Field(description="Must be true to close position at market")


class ClosePositionResponse(BaseModel):
    execution_id: str
    order_id: str | None = None
    status: str
    order_type: str = "sell"
    price_type: str = "market"
    option_symbol: str | None = None
    direction: str | None = None
    sandbox: bool = False


class ExitAllPositionsRequest(BaseModel):
    confirmed: bool = Field(description="Must be true to exit all open positions")
    segment: str | None = Field(
        default=None,
        description="Optional Upstox segment filter, e.g. NSE_FO",
    )
    tag: str | None = Field(
        default=None,
        description="Optional order tag filter (intraday only)",
    )


class ExitAllPositionsResponse(BaseModel):
    status: str
    order_ids: list[str] = Field(default_factory=list)
    total: int = 0
    success: int = 0
    error: int = 0
    sandbox: bool = False


class SupportResistanceResponse(BaseModel):
    level_type: str
    price: float
    touch_count: int
    volume_score: float
    scope: str = "global"
    strength: float = 0.0
    label: str | None = None
    source_data_timeframe: str | None = None
    calculation_version: str | None = None
    active_from: datetime | None = None
    active_until: datetime | None = None


class Sr15mLevelRow(BaseModel):
    price: float
    strength: float
    touches: int
    distance_points: float
    status: str = "active"
    zone_low: float | None = None
    zone_high: float | None = None


class Sr15mMarketLevelsResponse(BaseModel):
    timeframe: str = "15m"
    current_price: float
    supports: list[Sr15mLevelRow] = Field(default_factory=list)
    resistances: list[Sr15mLevelRow] = Field(default_factory=list)


class DashboardTodayStats(BaseModel):
    completed: int = 0
    cancelled: int = 0
    pnl: float | None = None


class AccountDayResponse(BaseModel):
    opening_equity: float | None = None
    today_pnl: float | None = None
    current_equity: float | None = None
    source: str = "unavailable"


class DashboardSummaryResponse(BaseModel):
    timeframe: str = "3m"
    target_points: float = 10.0
    market_open: bool = True
    authenticated: bool = False
    market: MarketOverviewResponse | None = None
    overlay: ChartOverlayResponse | None = None
    executions: list[ExecutionListItem] = Field(default_factory=list)
    positions: list[PositionItem] = Field(default_factory=list)
    today_stats: DashboardTodayStats = Field(default_factory=DashboardTodayStats)
    account_day: AccountDayResponse = Field(default_factory=AccountDayResponse)


class HealthResponse(BaseModel):
    status: str
    version: str
    market_open: bool
