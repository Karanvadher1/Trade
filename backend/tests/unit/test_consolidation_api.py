"""API-level tests for consolidation scanner routes (no live Upstox)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.consolidation import router


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")

    async def _ok():
        return True

    async def _session():
        session = MagicMock()
        session.commit = AsyncMock()
        yield session

    from app.dependencies.upstox_token import ensure_upstox_token
    from app.infrastructure.database.session import get_db_session

    app.dependency_overrides[ensure_upstox_token] = _ok
    app.dependency_overrides[get_db_session] = _session
    return TestClient(app)


def test_filters_endpoint(client: TestClient):
    resp = client.get("/api/v1/consolidation/filters")
    assert resp.status_code == 200
    body = resp.json()
    assert "15m" in body["timeframes"]
    assert "score_presets" in body
    assert body["per_page_options"] == [20, 50, 100]


def test_list_stocks_pagination_shape(client: TestClient):
    fake = {
        "data": [],
        "page": 1,
        "per_page": 50,
        "total": 0,
    }
    with patch("app.api.v1.consolidation._scanner") as mock_scanner:
        svc = MagicMock()
        svc.results.list_results = AsyncMock(return_value=fake)
        mock_scanner.return_value = svc
        resp = client.get("/api/v1/consolidation/stocks?page=1&per_page=50")
    assert resp.status_code == 200
    body = resp.json()
    assert body["page"] == 1
    assert body["per_page"] == 50
    assert body["total"] == 0
    assert body["data"] == []


def test_trade_info_endpoint(client: TestClient):
    from uuid import uuid4

    from app.services.consolidation.nse_quote import NseTradeInfo

    equity_id = uuid4()
    equity = MagicMock()
    equity.id = equity_id
    equity.trading_symbol = "RELIANCE"
    info = NseTradeInfo(
        symbol="RELIANCE",
        traded_volume=100000,
        traded_volume_lakhs=1.0,
        traded_value=50_000_000,
        traded_value_cr=5.0,
        total_market_cap=100_000_000_000,
        total_market_cap_cr=10_000.0,
        free_float_market_cap=60_000_000_000,
        free_float_market_cap_cr=6_000.0,
        impact_cost=0.02,
        face_value=10,
        applicable_margin_rate=12.5,
        delivery_to_traded_qty_pct=40.0,
    )
    with patch("app.api.v1.consolidation._scanner") as mock_scanner:
        svc = MagicMock()
        svc.universe.get_by_id = AsyncMock(return_value=equity)
        svc.trade_info.get_or_refresh = AsyncMock(return_value=info)
        mock_scanner.return_value = svc
        resp = client.get(f"/api/v1/consolidation/stocks/{equity_id}/trade-info")
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "RELIANCE"
    assert body["total_market_cap_cr"] == 10_000.0
    assert body["traded_volume_lakhs"] == 1.0
    assert body["stale"] is False
