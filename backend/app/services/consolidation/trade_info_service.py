"""Persist NSE tradeInfo snapshots and sync company market cap."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.models import (
    ConsolidationResultModel,
    EquityInstrumentModel,
    EquityMarketCapModel,
    EquityTradeInfoModel,
)
from app.services.consolidation.nse_quote import NseQuoteClient, NseTradeInfo
from app.services.chart_patterns.validity import is_still_valid, trade_info_valid_until

logger = logging.getLogger(__name__)

# Legacy fallback when valid_until column is unset
CACHE_TTL = timedelta(minutes=5)


class EquityTradeInfoService:
    def __init__(
        self,
        session: AsyncSession,
        client: NseQuoteClient | None = None,
    ) -> None:
        self._session = session
        self._client = client or NseQuoteClient()

    async def get_cached(self, equity_id: uuid.UUID) -> EquityTradeInfoModel | None:
        result = await self._session.execute(
            select(EquityTradeInfoModel).where(EquityTradeInfoModel.equity_id == equity_id)
        )
        return result.scalar_one_or_none()

    def _is_fresh(self, row: EquityTradeInfoModel | None) -> bool:
        if row is None or row.fetched_at is None:
            return False
        if getattr(row, "valid_until", None) is not None:
            return is_still_valid(row.valid_until)
        fetched = row.fetched_at
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - fetched < CACHE_TTL

    async def get_or_refresh(
        self,
        equity: EquityInstrumentModel,
        *,
        force: bool = False,
    ) -> NseTradeInfo:
        cached = await self.get_cached(equity.id)
        if not force and self._is_fresh(cached) and cached is not None:
            return self.model_to_info(cached, equity.trading_symbol)

        info = await self._client.fetch_symbol_data(equity.trading_symbol)
        await self._persist(equity, info)
        return info

    @staticmethod
    def model_to_info(row: EquityTradeInfoModel, symbol: str) -> NseTradeInfo:
        mcap = float(row.total_market_cap) if row.total_market_cap is not None else None
        ffmc = float(row.free_float_market_cap) if row.free_float_market_cap is not None else None
        traded_value = float(row.traded_value) if row.traded_value is not None else None
        volume = float(row.traded_volume) if row.traded_volume is not None else None
        return NseTradeInfo(
            symbol=symbol,
            traded_volume=volume,
            traded_volume_lakhs=(volume / 100_000.0) if volume is not None else None,
            traded_value=traded_value,
            traded_value_cr=(traded_value / 10_000_000.0) if traded_value is not None else None,
            total_market_cap=mcap,
            total_market_cap_cr=(mcap / 10_000_000.0) if mcap is not None else None,
            free_float_market_cap=ffmc,
            free_float_market_cap_cr=(ffmc / 10_000_000.0) if ffmc is not None else None,
            impact_cost=float(row.impact_cost) if row.impact_cost is not None else None,
            face_value=float(row.face_value) if row.face_value is not None else None,
            applicable_margin_rate=(
                float(row.applicable_margin_rate) if row.applicable_margin_rate is not None else None
            ),
            delivery_to_traded_qty_pct=(
                float(row.delivery_to_traded_qty_pct)
                if row.delivery_to_traded_qty_pct is not None
                else None
            ),
            issued_size=float(row.issued_size) if row.issued_size is not None else None,
            last_price=float(row.last_price) if row.last_price is not None else None,
            fetched_at=row.fetched_at.replace(tzinfo=timezone.utc)
            if row.fetched_at.tzinfo is None
            else row.fetched_at,
            raw=row.raw or {},
        )

    async def _persist(self, equity: EquityInstrumentModel, info: NseTradeInfo) -> None:
        now = datetime.now(timezone.utc)
        valid_until = trade_info_valid_until(now=now)
        values = {
            "id": uuid.uuid4(),
            "equity_id": equity.id,
            "traded_volume": info.traded_volume,
            "traded_value": info.traded_value,
            "total_market_cap": info.total_market_cap,
            "free_float_market_cap": info.free_float_market_cap,
            "impact_cost": info.impact_cost,
            "face_value": info.face_value,
            "applicable_margin_rate": info.applicable_margin_rate,
            "delivery_to_traded_qty_pct": info.delivery_to_traded_qty_pct,
            "issued_size": info.issued_size,
            "last_price": info.last_price,
            "raw": info.raw,
            "fetched_at": now,
            "valid_until": valid_until,
            "updated_at": now,
            "created_at": now,
        }
        stmt = insert(EquityTradeInfoModel).values(**values)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_equity_trade_info_equity",
            set_={
                "traded_volume": values["traded_volume"],
                "traded_value": values["traded_value"],
                "total_market_cap": values["total_market_cap"],
                "free_float_market_cap": values["free_float_market_cap"],
                "impact_cost": values["impact_cost"],
                "face_value": values["face_value"],
                "applicable_margin_rate": values["applicable_margin_rate"],
                "delivery_to_traded_qty_pct": values["delivery_to_traded_qty_pct"],
                "issued_size": values["issued_size"],
                "last_price": values["last_price"],
                "raw": values["raw"],
                "fetched_at": values["fetched_at"],
                "valid_until": values["valid_until"],
                "updated_at": values["updated_at"],
            },
        )
        await self._session.execute(stmt)

        if info.face_value is not None and info.face_value > 0:
            equity.face_value = info.face_value
            equity.updated_at = now

        if info.total_market_cap is not None and info.total_market_cap > 0:
            await self._upsert_market_cap(equity, info, now)
            await self._session.execute(
                update(ConsolidationResultModel)
                .where(ConsolidationResultModel.equity_id == equity.id)
                .values(market_cap=info.total_market_cap)
            )

        await self._session.flush()

    async def _upsert_market_cap(
        self,
        equity: EquityInstrumentModel,
        info: NseTradeInfo,
        now: datetime,
    ) -> None:
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        values = {
            "id": uuid.uuid4(),
            "equity_id": equity.id,
            "market_cap": info.total_market_cap,
            "outstanding_shares": info.issued_size,
            "equity_capital": None,
            "face_value": info.face_value,
            "source": "nse",
            "effective_date": day,
            "fetched_at": now,
            "financial_period": None,
            "data_status": "ok",
            "raw": info.raw,
        }
        stmt = insert(EquityMarketCapModel).values(**values)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_equity_mcap_period",
            set_={
                "market_cap": values["market_cap"],
                "outstanding_shares": values["outstanding_shares"],
                "face_value": values["face_value"],
                "fetched_at": values["fetched_at"],
                "data_status": values["data_status"],
                "raw": values["raw"],
            },
        )
        await self._session.execute(stmt)
