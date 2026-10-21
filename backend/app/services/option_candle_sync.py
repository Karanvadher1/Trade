"""Backfill ITM option OHLC so dual underlying+option setup detection has history."""

from __future__ import annotations

import logging

from app.core.domain.entities.candle import OptionCandle
from app.core.interfaces.repositories import IOptionCandleRepository
from app.infrastructure.upstox.instrument_keys import is_synthetic_option_key
from app.infrastructure.upstox.market_data import UpstoxMarketDataService
from app.services.candle_service import TIMEFRAME_MINUTES
from app.services.option_selector import SelectedOption

logger = logging.getLogger(__name__)


async def sync_option_intraday_candles(
    option: SelectedOption,
    timeframe: str,
    market_data: UpstoxMarketDataService,
    option_candle_repo: IOptionCandleRepository,
) -> int:
    """Fetch today's closed candles for an ITM option at the algo timeframe."""
    if not option.instrument_key or is_synthetic_option_key(option.instrument_key):
        return 0

    minutes = TIMEFRAME_MINUTES.get(timeframe, 3)
    try:
        raw = await market_data.get_intraday_candles_v3(option.instrument_key, minutes)
    except Exception as e:
        logger.debug(
            "Option candle sync failed for %s: %s",
            option.option_symbol,
            e,
        )
        return 0

    if not raw:
        try:
            raw = await market_data.get_intraday_candles(
                option.instrument_key,
                "1minute" if minutes == 1 else f"{minutes}minute",
            )
        except Exception as e:
            logger.debug(
                "Option candle V2 sync failed for %s: %s",
                option.option_symbol,
                e,
            )
            return 0

    if not raw:
        return 0

    batch = [
        OptionCandle(
            instrument_key=option.instrument_key,
            option_symbol=option.option_symbol,
            option_type=option.option_type,
            strike_price=option.strike_price,
            timeframe=timeframe,
            timestamp=candle.timestamp,
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
            volume=candle.volume,
            oi=0,
        )
        for candle in raw
    ]
    saved = await option_candle_repo.upsert_candles(batch)

    if saved:
        logger.info(
            "Synced %d %s candles for %s (%s)",
            saved,
            timeframe,
            option.option_symbol,
            option.instrument_key,
        )
    return saved


async def sync_itm_option_candles(
    ce: SelectedOption | None,
    pe: SelectedOption | None,
    timeframe: str,
    market_data: UpstoxMarketDataService,
    option_candle_repo: IOptionCandleRepository,
) -> int:
    """Sync algo TF candles and 1m (for 1m→TF dual-confirm aggregation)."""
    total = 0
    timeframes = [timeframe]
    if timeframe != "1m":
        timeframes.append("1m")
    for opt in (ce, pe):
        if opt is None:
            continue
        for tf in timeframes:
            total += await sync_option_intraday_candles(
                opt, tf, market_data, option_candle_repo
            )
    return total
