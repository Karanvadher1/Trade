"""Market-cap persistence and refresh orchestration."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.models import EquityInstrumentModel, EquityMarketCapModel
from app.services.consolidation.defaults import ConsolidationConfig
from app.services.consolidation.fundamentals import FundamentalsProvider, FundamentalsSnapshot
from app.services.consolidation.fundamentals.upstox import UpstoxFundamentalsProvider

logger = logging.getLogger(__name__)


class MarketCapService:
    def __init__(
        self,
        session: AsyncSession,
        provider: FundamentalsProvider,
        config: ConsolidationConfig | None = None,
    ) -> None:
        self._session = session
        self._provider = provider
        self._config = config or ConsolidationConfig()

    async def get_latest(self, equity_id: uuid.UUID) -> EquityMarketCapModel | None:
        result = await self._session.execute(
            select(EquityMarketCapModel)
            .where(EquityMarketCapModel.equity_id == equity_id)
            .order_by(EquityMarketCapModel.fetched_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def needs_refresh(self, equity_id: uuid.UUID) -> bool:
        latest = await self.get_latest(equity_id)
        if latest is None:
            return True
        age = datetime.now(timezone.utc) - (
            latest.fetched_at.replace(tzinfo=timezone.utc)
            if latest.fetched_at.tzinfo is None
            else latest.fetched_at
        )
        return age > timedelta(days=self._config.fundamentals_refresh_days)

    async def refresh_equity(
        self,
        equity: EquityInstrumentModel,
        *,
        current_price: float | None = None,
        force: bool = False,
    ) -> EquityMarketCapModel | None:
        if not equity.isin:
            return None
        if not force and not await self.needs_refresh(equity.id):
            return await self.get_latest(equity.id)

        snap = await self._provider.fetch(
            equity.isin, face_value=float(equity.face_value) if equity.face_value else None
        )
        return await self._persist(equity, snap, current_price=current_price)

    async def update_market_cap_from_price(
        self,
        equity_id: uuid.UUID,
        price: float,
    ) -> float | None:
        """Recompute market_cap = price × outstanding_shares when shares known."""
        latest = await self.get_latest(equity_id)
        if not latest or not latest.outstanding_shares or latest.outstanding_shares <= 0:
            return float(latest.market_cap) if latest and latest.market_cap else None
        mcap = float(latest.outstanding_shares) * price
        latest.market_cap = mcap
        latest.fetched_at = datetime.now(timezone.utc)
        if latest.data_status == "missing":
            latest.data_status = "partial"
        elif latest.data_status == "partial" and mcap > 0:
            latest.data_status = "ok"
        await self._session.flush()
        return mcap

    async def refresh_batch(
        self,
        equities: list[EquityInstrumentModel],
        *,
        force: bool = False,
        max_items: int = 20,
    ) -> int:
        count = 0
        for equity in equities[:max_items]:
            try:
                if force or await self.needs_refresh(equity.id):
                    await self.refresh_equity(equity, force=force)
                    count += 1
            except Exception as exc:
                logger.warning("Market-cap refresh failed for %s: %s", equity.trading_symbol, exc)
        return count

    async def _persist(
        self,
        equity: EquityInstrumentModel,
        snap: FundamentalsSnapshot,
        *,
        current_price: float | None,
    ) -> EquityMarketCapModel:
        market_cap = snap.market_cap
        if market_cap is None and snap.outstanding_shares and current_price:
            market_cap = snap.outstanding_shares * current_price

        effective = snap.effective_date
        if effective.tzinfo is None:
            effective = effective.replace(tzinfo=timezone.utc)

        values = {
            "id": uuid.uuid4(),
            "equity_id": equity.id,
            "market_cap": market_cap,
            "outstanding_shares": snap.outstanding_shares,
            "equity_capital": snap.equity_capital,
            "face_value": snap.face_value or (
                float(equity.face_value) if equity.face_value else None
            ),
            "source": snap.source,
            "effective_date": effective,
            "fetched_at": datetime.now(timezone.utc),
            "financial_period": snap.financial_period,
            "data_status": snap.data_status if market_cap or snap.outstanding_shares else "missing",
            "raw": snap.raw,
        }
        stmt = insert(EquityMarketCapModel).values(**values)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_equity_mcap_period",
            set_={
                "market_cap": values["market_cap"],
                "outstanding_shares": values["outstanding_shares"],
                "equity_capital": values["equity_capital"],
                "face_value": values["face_value"],
                "fetched_at": values["fetched_at"],
                "financial_period": values["financial_period"],
                "data_status": values["data_status"],
                "raw": values["raw"],
            },
        )
        await self._session.execute(stmt)
        await self._session.flush()
        return await self.get_latest(equity.id)  # type: ignore[return-value]


def build_default_market_cap_service(
    session: AsyncSession,
    upstox_client,
    config: ConsolidationConfig | None = None,
) -> MarketCapService:
    return MarketCapService(session, UpstoxFundamentalsProvider(upstox_client), config)
