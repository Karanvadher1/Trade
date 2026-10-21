"""Persistence and query layer for consolidation scan results."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.infrastructure.database.models import (
    ConsolidationResultModel,
    ConsolidationScanCursorModel,
    EquityInstrumentModel,
)
from app.services.chart_patterns.validity import compute_pattern_valid_until, is_still_valid
from app.services.consolidation.categories import categorize_market_cap
from app.services.consolidation.defaults import ConsolidationConfig
from app.services.consolidation.detector import ConsolidationAnalysis

_ALGORITHM_VERSION = "consolidation-v1"


class ConsolidationResultRepository:
    def __init__(self, session: AsyncSession, config: ConsolidationConfig | None = None) -> None:
        self._session = session
        self._config = config or ConsolidationConfig()

    async def get_raw(
        self, equity_id: uuid.UUID, timeframe: str
    ) -> ConsolidationResultModel | None:
        result = await self._session.execute(
            select(ConsolidationResultModel).where(
                ConsolidationResultModel.equity_id == equity_id,
                ConsolidationResultModel.timeframe == timeframe,
            )
        )
        return result.scalar_one_or_none()

    def is_result_fresh(self, row: ConsolidationResultModel | None) -> bool:
        if row is None:
            return False
        if row.valid_until is not None:
            return is_still_valid(row.valid_until)
        # Legacy rows without valid_until: fall back to age-based recent window
        return self.freshness(row.detected_at) in ("LIVE", "RECENT")

    async def upsert_result(
        self,
        equity: EquityInstrumentModel,
        timeframe: str,
        analysis: ConsolidationAnalysis,
        *,
        market_cap: float | None,
        candle_timestamp: datetime | None,
        status: str = "ok",
        algorithm_version: str | None = None,
    ) -> ConsolidationResultModel:
        now = datetime.now(timezone.utc)
        valid_until = compute_pattern_valid_until(candle_timestamp, timeframe, now=now)
        values = {
            "id": uuid.uuid4(),
            "equity_id": equity.id,
            "timeframe": timeframe,
            "is_consolidating": analysis.is_consolidating,
            "score": analysis.score,
            "range_high": analysis.range_high,
            "range_low": analysis.range_low,
            "range_width_percent": analysis.range_width_percent,
            "support": analysis.support,
            "resistance": analysis.resistance,
            "support_touches": analysis.support_touches,
            "resistance_touches": analysis.resistance_touches,
            "atr": analysis.atr,
            "atr_compression": analysis.atr_compression,
            "trend_slope": analysis.trend_slope,
            "duration_candles": analysis.duration_candles,
            "duration_minutes": analysis.duration_minutes,
            "current_price": analysis.current_price,
            "market_cap": market_cap,
            "avg_volume": analysis.avg_volume,
            "traded_value": analysis.traded_value,
            "pressure": analysis.pressure,
            "candle_timestamp": candle_timestamp,
            "valid_until": valid_until,
            "algorithm_version": algorithm_version or _ALGORITHM_VERSION,
            "detected_at": now,
            "status": status,
            "details": {
                "components": analysis.components,
                "reason": analysis.reason,
            },
        }
        stmt = insert(ConsolidationResultModel).values(**values)
        update_cols = {k: values[k] for k in values if k not in ("id", "equity_id", "timeframe")}
        stmt = stmt.on_conflict_do_update(
            constraint="uq_consolidation_equity_tf",
            set_=update_cols,
        )
        await self._session.execute(stmt)
        await self._session.flush()
        result = await self._session.execute(
            select(ConsolidationResultModel).where(
                ConsolidationResultModel.equity_id == equity.id,
                ConsolidationResultModel.timeframe == timeframe,
            )
        )
        return result.scalar_one()

    async def list_results(
        self,
        *,
        timeframe: str | None = None,
        min_score: float | None = None,
        max_score: float | None = None,
        consolidating_only: bool = True,
        market_cap_min: float | None = None,
        market_cap_max: float | None = None,
        market_cap_category: str | None = None,
        min_duration_minutes: int | None = None,
        max_range_width: float | None = None,
        min_range_width: float | None = None,
        min_avg_volume: float | None = None,
        min_traded_value: float | None = None,
        pressure: str | None = None,
        sort_by: str = "score",
        sort_dir: str = "desc",
        page: int = 1,
        per_page: int = 50,
    ) -> dict[str, Any]:
        filters = []
        if consolidating_only:
            filters.append(ConsolidationResultModel.is_consolidating.is_(True))
        if timeframe:
            filters.append(ConsolidationResultModel.timeframe == timeframe)
        if min_score is not None:
            filters.append(ConsolidationResultModel.score >= min_score)
        if max_score is not None:
            filters.append(ConsolidationResultModel.score <= max_score)
        if market_cap_min is not None:
            filters.append(ConsolidationResultModel.market_cap >= market_cap_min)
        if market_cap_max is not None:
            filters.append(ConsolidationResultModel.market_cap <= market_cap_max)
        if min_duration_minutes is not None:
            filters.append(ConsolidationResultModel.duration_minutes >= min_duration_minutes)
        if max_range_width is not None:
            filters.append(ConsolidationResultModel.range_width_percent <= max_range_width)
        if min_range_width is not None:
            filters.append(ConsolidationResultModel.range_width_percent >= min_range_width)
        if min_avg_volume is not None:
            filters.append(ConsolidationResultModel.avg_volume >= min_avg_volume)
        if min_traded_value is not None:
            filters.append(ConsolidationResultModel.traded_value >= min_traded_value)
        if pressure:
            filters.append(ConsolidationResultModel.pressure == pressure)

        stmt = (
            select(ConsolidationResultModel)
            .options(selectinload(ConsolidationResultModel.equity))
            .where(and_(*filters) if filters else True)
        )

        # Category filter applied in Python after fetch is expensive; approximate with thresholds
        if market_cap_category and market_cap_category != "All":
            cats = {c.name: c for c in self._config.market_cap_categories}
            cat = cats.get(market_cap_category)
            if cat:
                if cat.min_inr is not None:
                    stmt = stmt.where(ConsolidationResultModel.market_cap >= cat.min_inr)
                if cat.max_inr is not None:
                    stmt = stmt.where(ConsolidationResultModel.market_cap < cat.max_inr)
            elif market_cap_category == "Unknown":
                stmt = stmt.where(ConsolidationResultModel.market_cap.is_(None))

        sort_map = {
            "score": ConsolidationResultModel.score,
            "market_cap": ConsolidationResultModel.market_cap,
            "current_price": ConsolidationResultModel.current_price,
            "range_width_percent": ConsolidationResultModel.range_width_percent,
            "duration_minutes": ConsolidationResultModel.duration_minutes,
            "avg_volume": ConsolidationResultModel.avg_volume,
            "detected_at": ConsolidationResultModel.detected_at,
        }
        col = sort_map.get(sort_by, ConsolidationResultModel.score)
        stmt = stmt.order_by(col.asc() if sort_dir == "asc" else col.desc())

        count_stmt = select(func.count()).select_from(ConsolidationResultModel)
        if filters:
            count_stmt = count_stmt.where(and_(*filters))
        # Re-apply category thresholds on count
        if market_cap_category and market_cap_category not in ("All", "Unknown"):
            cats = {c.name: c for c in self._config.market_cap_categories}
            cat = cats.get(market_cap_category)
            if cat:
                if cat.min_inr is not None:
                    count_stmt = count_stmt.where(ConsolidationResultModel.market_cap >= cat.min_inr)
                if cat.max_inr is not None:
                    count_stmt = count_stmt.where(ConsolidationResultModel.market_cap < cat.max_inr)
        elif market_cap_category == "Unknown":
            count_stmt = count_stmt.where(ConsolidationResultModel.market_cap.is_(None))

        total = int((await self._session.execute(count_stmt)).scalar() or 0)
        page = max(page, 1)
        per_page = min(max(per_page, 1), 100)
        offset = (page - 1) * per_page
        result = await self._session.execute(stmt.offset(offset).limit(per_page))
        rows = list(result.scalars().all())

        # Optional distance sorts handled post-query for small pages
        if sort_by in ("support_distance", "resistance_distance"):
            def dist(r: ConsolidationResultModel) -> float:
                price = float(r.current_price or 0)
                if sort_by == "support_distance":
                    return abs(price - float(r.support or price))
                return abs(float(r.resistance or price) - price)

            rows.sort(key=dist, reverse=(sort_dir == "desc"))

        return {
            "data": [self.serialize(r) for r in rows],
            "page": page,
            "per_page": per_page,
            "total": total,
        }

    async def get_detail(self, equity_id: uuid.UUID, timeframe: str | None = None) -> dict | None:
        stmt = (
            select(ConsolidationResultModel)
            .options(selectinload(ConsolidationResultModel.equity))
            .where(ConsolidationResultModel.equity_id == equity_id)
        )
        if timeframe:
            stmt = stmt.where(ConsolidationResultModel.timeframe == timeframe)
        else:
            stmt = stmt.order_by(ConsolidationResultModel.score.desc())
        stmt = stmt.limit(1)
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return self.serialize(row) if row else None

    def freshness(self, detected_at: datetime | None) -> str:
        if detected_at is None:
            return "UNAVAILABLE"
        now = datetime.now(timezone.utc)
        ts = detected_at if detected_at.tzinfo else detected_at.replace(tzinfo=timezone.utc)
        age_min = (now - ts).total_seconds() / 60
        if age_min <= self._config.live_result_minutes:
            return "LIVE"
        if age_min <= self._config.recent_result_minutes:
            return "RECENT"
        if age_min <= self._config.stale_result_minutes * 3:
            return "STALE"
        return "UNAVAILABLE"

    def serialize(self, row: ConsolidationResultModel) -> dict[str, Any]:
        equity = row.equity
        mcap = float(row.market_cap) if row.market_cap is not None else None
        return {
            "id": str(row.id),
            "equity_id": str(row.equity_id),
            "symbol": equity.trading_symbol if equity else None,
            "company_name": equity.company_name if equity else None,
            "instrument_key": equity.instrument_key if equity else None,
            "isin": equity.isin if equity else None,
            "timeframe": row.timeframe,
            "is_consolidating": row.is_consolidating,
            "score": float(row.score),
            "range_high": _f(row.range_high),
            "range_low": _f(row.range_low),
            "range_width_percent": _f(row.range_width_percent),
            "support": _f(row.support),
            "resistance": _f(row.resistance),
            "support_touches": row.support_touches,
            "resistance_touches": row.resistance_touches,
            "atr": _f(row.atr),
            "atr_compression": _f(row.atr_compression),
            "trend_slope": _f(row.trend_slope),
            "duration_candles": row.duration_candles,
            "duration_minutes": row.duration_minutes,
            "current_price": _f(row.current_price),
            "market_cap": mcap,
            "market_cap_category": categorize_market_cap(mcap, self._config.market_cap_categories),
            "avg_volume": _f(row.avg_volume),
            "traded_value": _f(row.traded_value),
            "pressure": row.pressure,
            "candle_timestamp": row.candle_timestamp.isoformat() if row.candle_timestamp else None,
            "valid_until": row.valid_until.isoformat() if getattr(row, "valid_until", None) else None,
            "algorithm_version": getattr(row, "algorithm_version", None) or "consolidation-v1",
            "detected_at": row.detected_at.isoformat() if row.detected_at else None,
            "freshness": self.freshness(row.detected_at),
            "status": row.status,
            "details": row.details,
        }

    async def get_cursor(self, job_name: str) -> ConsolidationScanCursorModel:
        result = await self._session.execute(
            select(ConsolidationScanCursorModel).where(
                ConsolidationScanCursorModel.job_name == job_name
            )
        )
        row = result.scalar_one_or_none()
        if row:
            return row
        row = ConsolidationScanCursorModel(
            job_name=job_name,
            updated_at=datetime.now(timezone.utc),
        )
        self._session.add(row)
        await self._session.flush()
        return row

    async def set_cursor(
        self,
        job_name: str,
        *,
        last_symbol: str | None,
        last_equity_id: uuid.UUID | None,
    ) -> None:
        cursor = await self.get_cursor(job_name)
        cursor.last_symbol = last_symbol
        cursor.last_equity_id = last_equity_id
        cursor.updated_at = datetime.now(timezone.utc)
        await self._session.flush()


def _f(v) -> float | None:
    return float(v) if v is not None else None
