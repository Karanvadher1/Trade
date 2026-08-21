"""Strategy overlay events on /ws/market — isolated from price tick path."""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.live.market_broadcast import broadcast_market_ws

logger = logging.getLogger(__name__)


async def handle_trade_setup(session: AsyncSession, data) -> None:
    from app.api.v1.trade_helpers import setup_to_dict

    setup_event = getattr(data, "_event_type", None)
    await broadcast_market_ws("trade_setup", setup_to_dict(data, setup_event))
    await session.commit()


async def handle_trade_signal(session: AsyncSession, data, alert_engine) -> None:
    from app.api.v1.trade_helpers import signal_to_dict
    from app.core.domain.enums import SignalStatus
    from app.infrastructure.database.repositories.candle_repository import (
        CandleRepository,
        OptionCandleRepository,
    )
    from app.infrastructure.database.repositories.trade_repository import (
        TradeSetupRepository,
        TradeSignalRepository,
    )
    from app.services.auto_trade import try_auto_execute_signal

    setup_repo = TradeSetupRepository(session)
    signal_repo = TradeSignalRepository(session)
    nifty_setup = await setup_repo.get_by_id(data.nifty_setup_id)
    option_setup = await setup_repo.get_by_id(data.option_setup_id)
    nifty_candles = await CandleRepository(session).get_candles("NIFTY", data.timeframe)
    option_candles = await OptionCandleRepository(session).get_candles(
        data.instrument_key, data.timeframe
    )
    today_executions = await signal_repo.count_today_buy_executions()
    today_pnl = await signal_repo.sum_today_pnl()

    approved = await alert_engine.process_signal(
        data,
        nifty_candles,
        option_candles,
        nifty_setup=nifty_setup,
        option_setup=option_setup,
        today_executions=today_executions,
        today_pnl=today_pnl,
    )
    if approved:
        await broadcast_market_ws(
            "trade_signal", signal_to_dict(data, nifty_setup)
        )
        await try_auto_execute_signal(data, session)
    else:
        data.status = SignalStatus.IGNORED
        await signal_repo.update(data)
        logger.info("Signal %s blocked — not trading or alerting", data.id)
    await session.commit()
