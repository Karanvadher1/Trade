"""Equity universe synchronization from Upstox BOD + optional NSE face values."""

from __future__ import annotations

import csv
import gzip
import io
import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.models import EquityInstrumentModel
from app.services.consolidation.defaults import ConsolidationConfig

logger = logging.getLogger(__name__)


class EquityUniverseService:
    def __init__(
        self,
        session: AsyncSession,
        config: ConsolidationConfig | None = None,
    ) -> None:
        self._session = session
        self._config = config or ConsolidationConfig()

    async def sync_nse_eq(self) -> dict[str, int]:
        """Download Upstox NSE instruments and upsert EQ rows. Idempotent."""
        instruments = await self._download_nse_instruments()
        eq_rows = [
            row
            for row in instruments
            if str(row.get("segment", "")).upper() == "NSE_EQ"
            and str(row.get("instrument_type", "")).upper() == "EQ"
            and str(row.get("security_type", "NORMAL")).upper() in ("NORMAL", "IPO", "")
        ]
        face_by_isin = await self._download_nse_face_values()
        now = datetime.now(timezone.utc)
        seen_keys: set[str] = set()
        upserted = 0

        for row in eq_rows:
            key = str(row.get("instrument_key") or "").strip()
            symbol = str(row.get("trading_symbol") or "").strip()
            if not key or not symbol:
                continue
            seen_keys.add(key)
            isin = (str(row.get("isin") or "").strip().upper() or None)
            face = face_by_isin.get(isin) if isin else None
            if face is None and row.get("face_value") is not None:
                try:
                    face = float(row["face_value"])
                except (TypeError, ValueError):
                    face = None

            values = {
                "id": __import__("uuid").uuid4(),
                "exchange": str(row.get("exchange") or "NSE"),
                "segment": "NSE_EQ",
                "instrument_key": key,
                "trading_symbol": symbol,
                "company_name": str(row.get("name") or row.get("short_name") or "") or None,
                "isin": isin,
                "instrument_type": "EQ",
                "security_type": str(row.get("security_type") or "NORMAL") or None,
                "series": "EQ",
                "tick_size": _float_or_none(row.get("tick_size")),
                "lot_size": _int_or_none(row.get("lot_size")),
                "expiry": None,
                "face_value": face,
                "exchange_token": str(row.get("exchange_token") or "") or None,
                "is_active": True,
                "last_synced_at": now,
                "created_at": now,
                "updated_at": now,
            }
            stmt = insert(EquityInstrumentModel).values(**values)
            update_set = {
                "trading_symbol": values["trading_symbol"],
                "company_name": values["company_name"],
                "isin": values["isin"],
                "security_type": values["security_type"],
                "tick_size": values["tick_size"],
                "lot_size": values["lot_size"],
                "exchange_token": values["exchange_token"],
                "is_active": True,
                "last_synced_at": now,
                "updated_at": now,
            }
            if values["face_value"] is not None:
                update_set["face_value"] = values["face_value"]
            stmt = stmt.on_conflict_do_update(
                constraint="uq_equity_instrument_key",
                set_=update_set,
            )
            await self._session.execute(stmt)
            upserted += 1

        # Mark instruments missing from this sync as inactive
        deactivated = 0
        if seen_keys:
            result = await self._session.execute(
                select(EquityInstrumentModel).where(EquityInstrumentModel.is_active.is_(True))
            )
            for model in result.scalars().all():
                if model.instrument_key not in seen_keys:
                    model.is_active = False
                    model.updated_at = now
                    deactivated += 1

        await self._session.flush()
        logger.info(
            "Equity universe sync upserted=%d deactivated=%d face_map=%d",
            upserted,
            deactivated,
            len(face_by_isin),
        )
        return {"upserted": upserted, "deactivated": deactivated, "active": len(seen_keys)}

    async def list_active(self, *, after_symbol: str | None = None, limit: int = 50):
        stmt = (
            select(EquityInstrumentModel)
            .where(EquityInstrumentModel.is_active.is_(True))
            .order_by(EquityInstrumentModel.trading_symbol.asc())
        )
        if after_symbol:
            stmt = stmt.where(EquityInstrumentModel.trading_symbol > after_symbol)
        stmt = stmt.limit(limit)
        result = await self._session.execute(stmt)
        rows = list(result.scalars().all())
        if len(rows) < limit and after_symbol:
            # wrap around
            wrap = await self._session.execute(
                select(EquityInstrumentModel)
                .where(EquityInstrumentModel.is_active.is_(True))
                .order_by(EquityInstrumentModel.trading_symbol.asc())
                .limit(limit - len(rows))
            )
            rows.extend(list(wrap.scalars().all()))
        return rows

    async def get_by_id(self, equity_id) -> EquityInstrumentModel | None:
        result = await self._session.execute(
            select(EquityInstrumentModel).where(EquityInstrumentModel.id == equity_id)
        )
        return result.scalar_one_or_none()

    async def get_by_symbol(self, symbol: str) -> EquityInstrumentModel | None:
        result = await self._session.execute(
            select(EquityInstrumentModel).where(
                EquityInstrumentModel.trading_symbol == symbol.upper(),
                EquityInstrumentModel.is_active.is_(True),
            )
        )
        return result.scalar_one_or_none()

    async def _download_nse_instruments(self) -> list[dict[str, Any]]:
        url = self._config.equity_sync_url
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            raw = resp.content
        if url.endswith(".gz") or raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        data = __import__("json").loads(raw.decode("utf-8"))
        if not isinstance(data, list):
            raise ValueError("Unexpected instruments payload")
        return data

    async def _download_nse_face_values(self) -> dict[str, float]:
        """Best-effort face-value map from NSE equity list (ISIN → face)."""
        url = self._config.nse_equity_list_url
        try:
            async with httpx.AsyncClient(
                timeout=60.0,
                headers={
                    "User-Agent": "Mozilla/5.0",
                    "Accept": "*/*",
                },
            ) as client:
                resp = await client.get(url)
                if resp.status_code >= 400:
                    logger.warning("NSE equity list HTTP %s — face values skipped", resp.status_code)
                    return {}
                text = resp.text
        except Exception as exc:
            logger.warning("NSE face-value download failed: %s", exc)
            return {}

        out: dict[str, float] = {}
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            isin = (row.get("ISIN NUMBER") or row.get("ISIN") or "").strip().upper()
            face_raw = row.get("FACE VALUE") or row.get("FACE_VALUE") or ""
            try:
                face = float(str(face_raw).strip())
            except (TypeError, ValueError):
                continue
            if isin and face > 0:
                out[isin] = face
        return out


def _float_or_none(v: Any) -> float | None:
    try:
        return float(v) if v is not None and str(v) != "" else None
    except (TypeError, ValueError):
        return None


def _int_or_none(v: Any) -> int | None:
    try:
        return int(float(v)) if v is not None and str(v) != "" else None
    except (TypeError, ValueError):
        return None
