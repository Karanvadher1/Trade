"""Automatic strategy trade execution (no manual confirmation)."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.exceptions import OrderExecutionError, RiskLimitError, SignalNotFoundError

logger = logging.getLogger(__name__)


def auto_execute_enabled() -> bool:
    from app.services.app_settings import get_effective_settings

    settings = get_settings()
    runtime = get_effective_settings().auto_execute_trades
    if runtime is not None:
        return bool(runtime)
    return bool(settings.default_auto_execute_trades)


async def try_auto_execute_signal(signal: TradeSignal, session: AsyncSession) -> None:
    """Place market buy when strategy emits a trade signal (if auto-trade is on).

    One trade per setup is enforced inside execute_order / strategy guards.
    After fill, order sync places Target + SL via should_place_auto_exit.
    """
    if not auto_execute_enabled():
        logger.debug("Auto buy skipped — auto_execute_trades is off")
        return

    settings = get_settings()
    if settings.ml_gate_enabled:
        try:
            import asyncio

            from app.ml_model.scoring import score_and_persist_snapshot

            prediction = None
            for _ in range(15):
                prediction = await score_and_persist_snapshot(signal.id)
                if prediction is not None:
                    break
                await asyncio.sleep(0.2)
            if prediction is not None and not prediction.get("recommend_buy"):
                logger.info(
                    "Auto buy skipped — ML gate score=%.3f < threshold=%.3f (%s)",
                    prediction["score"],
                    prediction["threshold"],
                    prediction.get("version"),
                )
                return
        except Exception:
            logger.exception(
                "ML gate check failed for %s — proceeding without gate", signal.id
            )

    from app.api.v1.orders import _finalize_order_changes, _make_order_service
    from app.services.app_settings import get_effective_settings

    lots = get_effective_settings().default_lots or settings.default_lots
    service = _make_order_service(session)

    try:
        await service.execute_order(
            signal.id,
            lots=lots,
            price_type="market",
            confirmed=True,
            release_strategy_pipeline=True,
            trade_origin="system",
        )
        await _finalize_order_changes(session)
        logger.info(
            "Auto buy placed for strategy signal %s (setup-linked; exits follow on fill)",
            signal.id,
        )
    except (OrderExecutionError, RiskLimitError, SignalNotFoundError) as exc:
        logger.warning("Auto buy skipped for signal %s: %s", signal.id, exc)
    except Exception as exc:
        logger.exception("Auto buy failed for signal %s: %s", signal.id, exc)
