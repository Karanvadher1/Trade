"""User-facing app settings (UI + risk limits), with env defaults."""

from __future__ import annotations

from datetime import time

from app.api.v1.schemas import SettingsResponse, SettingsUpdate
from app.config import get_settings
from app.infrastructure.database.models import SettingsModel


def default_settings_response() -> SettingsResponse:
    app = get_settings()
    return SettingsResponse(
        timeframe=app.default_timeframe,
        ce_itm_depth=app.default_ce_itm_depth,
        pe_itm_depth=app.default_pe_itm_depth,
        daily_max_trades=app.default_daily_max_trades,
        daily_loss_limit=app.default_daily_loss_limit,
        signal_cooldown_seconds=app.default_signal_cooldown_seconds,
        market_open_time=app.market_open_time,
        market_close_time=app.market_close_time,
        target_points=app.default_target_points,
        stop_loss_points=app.default_stop_loss_points,
        sr_min_setup_sr_gap_points=app.sr_min_setup_sr_gap_points,
        sr_max_favorable_sr_gap_points=app.sr_max_favorable_sr_gap_points,
        auto_execute_trades=app.default_auto_execute_trades,
        paper_trading=app.upstox_sandbox,
        default_lots=app.default_lots,
        nifty_lot_size=app.default_nifty_lot_size,
        filters_enabled={
            "vwap": False,
            "ema": False,
            "volume": False,
            "atr": False,
            "breadth": False,
            "vix": False,
            "sr_distance": False,
        },
        notification_channels=["browser", "desktop", "telegram"],
    )


_runtime_settings: SettingsResponse = default_settings_response()


def get_effective_settings() -> SettingsResponse:
    return _runtime_settings


def apply_settings_response(response: SettingsResponse) -> SettingsResponse:
    global _runtime_settings
    _runtime_settings = response
    return _runtime_settings


def merge_settings_update(update: SettingsUpdate) -> SettingsResponse:
    data = _runtime_settings.model_dump()
    for key, value in update.model_dump(exclude_none=True).items():
        data[key] = value
    return SettingsResponse(**data)


def _format_time(value: time | str | None, fallback: str) -> str:
    if value is None:
        return fallback
    if isinstance(value, str):
        return value
    return value.strftime("%H:%M")


def settings_response_from_row(
    row: SettingsModel,
    base: SettingsResponse | None = None,
) -> SettingsResponse:
    current = (base or default_settings_response()).model_dump()
    timeframe = row.timeframe
    if hasattr(timeframe, "value"):
        timeframe = timeframe.value
    current.update(
        {
            "timeframe": str(timeframe),
            "ce_itm_depth": row.ce_itm_depth,
            "pe_itm_depth": row.pe_itm_depth,
            "daily_max_trades": row.daily_max_trades,
            "daily_loss_limit": float(row.daily_loss_limit),
            "signal_cooldown_seconds": row.signal_cooldown_seconds,
            "market_open_time": _format_time(row.market_open_time, current["market_open_time"]),
            "market_close_time": _format_time(row.market_close_time, current["market_close_time"]),
            "filters_enabled": row.filters_enabled or current["filters_enabled"],
            "telegram_chat_id": row.telegram_chat_id,
            "notification_channels": row.notification_channels or current["notification_channels"],
        }
    )
    if row.target_points is not None:
        current["target_points"] = float(row.target_points)
    if row.stop_loss_points is not None:
        current["stop_loss_points"] = float(row.stop_loss_points)
    if row.sr_min_setup_sr_gap_points is not None:
        current["sr_min_setup_sr_gap_points"] = float(row.sr_min_setup_sr_gap_points)
    if row.sr_max_favorable_sr_gap_points is not None:
        current["sr_max_favorable_sr_gap_points"] = float(
            row.sr_max_favorable_sr_gap_points
        )
    if row.paper_trading is not None:
        current["paper_trading"] = bool(row.paper_trading)
    if row.auto_execute_trades is not None:
        current["auto_execute_trades"] = bool(row.auto_execute_trades)
    return SettingsResponse(**current)


def persisted_settings_fields(response: SettingsResponse) -> dict:
    return {
        "timeframe": response.timeframe,
        "ce_itm_depth": response.ce_itm_depth,
        "pe_itm_depth": response.pe_itm_depth,
        "daily_max_trades": response.daily_max_trades,
        "daily_loss_limit": response.daily_loss_limit,
        "signal_cooldown_seconds": response.signal_cooldown_seconds,
        "market_open_time": response.market_open_time,
        "market_close_time": response.market_close_time,
        "target_points": response.target_points,
        "stop_loss_points": response.stop_loss_points,
        "sr_min_setup_sr_gap_points": response.sr_min_setup_sr_gap_points,
        "sr_max_favorable_sr_gap_points": response.sr_max_favorable_sr_gap_points,
        "paper_trading": response.paper_trading,
        "auto_execute_trades": response.auto_execute_trades,
        "filters_enabled": response.filters_enabled,
        "telegram_chat_id": response.telegram_chat_id,
        "notification_channels": response.notification_channels,
    }
