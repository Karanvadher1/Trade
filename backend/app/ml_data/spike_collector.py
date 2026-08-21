"""Persist sudden price-spike events — fire-and-forget, trade-safe."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime

from app.config import get_settings
from app.infrastructure.database.session import async_session_factory
from app.ml_data.spike_detector import SpikeDetector, SpikeEvent

logger = logging.getLogger(__name__)

_detector: SpikeDetector | None = None


def get_spike_detector() -> SpikeDetector:
    global _detector
    if _detector is None:
        s = get_settings()
        _detector = SpikeDetector(
            nifty_points=s.ml_spike_nifty_points,
            nifty_window_sec=s.ml_spike_nifty_window_sec,
            option_pct=s.ml_spike_option_pct,
            option_points=s.ml_spike_option_points,
            option_window_sec=s.ml_spike_option_window_sec,
            cooldown_sec=s.ml_spike_cooldown_sec,
        )
    return _detector


def _schedule(coro) -> None:
    try:
        loop = asyncio.get_running_loop()
        task = loop.create_task(coro)

        def _done(t: asyncio.Task) -> None:
            try:
                t.result()
            except Exception:
                logger.exception("ml_data spike persist failed")

        task.add_done_callback(_done)
    except RuntimeError:
        logger.debug("ml_data spike: no event loop")


async def _commit_spike(event: SpikeEvent) -> None:
    from app.infrastructure.database.models import PriceSpikeEventModel

    async with async_session_factory() as session:
        session.add(
            PriceSpikeEventModel(
                id=uuid.uuid4(),
                detected_at=event.detected_at,
                asset_kind=event.asset_kind,
                instrument_key=event.instrument_key,
                symbol=event.symbol,
                option_type=event.option_type,
                spike_direction=event.spike_direction,
                price_before=event.price_before,
                price_after=event.price_after,
                change_pts=event.change_pts,
                change_pct=event.change_pct,
                window_sec=event.window_sec,
                pts_per_sec=event.pts_per_sec,
                volume=event.volume,
                nifty_ltp=event.nifty_ltp,
                context={
                    "source": "websocket_tick",
                },
            )
        )
        await session.commit()
    logger.info(
        "ml_data spike %s %s %s %.2f→%.2f (Δ%.2f / %.2fs)",
        event.asset_kind,
        event.spike_direction,
        event.symbol,
        event.price_before,
        event.price_after,
        event.change_pts,
        event.window_sec,
    )


def observe_price_tick(
    *,
    instrument_key: str,
    symbol: str,
    price,
    ts: datetime | None = None,
    volume: int = 0,
    asset_kind: str,
    option_type: str | None = None,
    nifty_ltp=None,
) -> None:
    """Call on every relevant WS tick. Safe no-op if spikes disabled."""
    try:
        settings = get_settings()
        if not settings.ml_spike_enabled:
            return
        event = get_spike_detector().observe(
            instrument_key=instrument_key,
            symbol=symbol,
            price=price,
            ts=ts,
            volume=volume,
            asset_kind=asset_kind,  # type: ignore[arg-type]
            option_type=option_type,
            nifty_ltp=nifty_ltp,
        )
        if event is not None:
            _schedule(_commit_spike(event))
    except Exception:
        logger.exception("ml_data spike observe failed")
