"""API-level tests for chart-patterns and wishlists facades."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.chart_patterns import router as patterns_router
from app.api.v1.wishlists import router as wishlists_router


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(patterns_router, prefix="/api/v1")
    app.include_router(wishlists_router, prefix="/api/v1")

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


def test_list_patterns(client: TestClient):
    resp = client.get("/api/v1/chart-patterns/patterns")
    assert resp.status_code == 200
    body = resp.json()
    assert body["default_pattern"] == "consolidation"
    keys = [p["key"] for p in body["patterns"]]
    assert "consolidation" in keys
    assert any(op["key"] == "between" for op in body["market_cap_operators"])
    presets = body["market_cap_presets"]
    assert any(p["key"] == "lt_100" for p in presets)
    assert any(p["label"].startswith("<") for p in presets)


def test_pattern_results_shape(client: TestClient):
    fake = {"data": [], "page": 1, "per_page": 50, "total": 0}
    with patch("app.api.v1.chart_patterns._scanner") as mock_scanner:
        svc = MagicMock()
        svc.results.list_results = AsyncMock(return_value=fake)
        mock_scanner.return_value = svc
        with patch("app.api.v1.chart_patterns.WishlistService") as MockWish:
            inst = MagicMock()
            inst.resolve_user = AsyncMock(side_effect=PermissionError("no user"))
            MockWish.return_value = inst
            resp = client.get(
                "/api/v1/chart-patterns/results?pattern=consolidation&timeframe=15m&market_cap_op=any"
            )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 0
    assert body["pattern"] == "consolidation"


def test_unknown_pattern_404(client: TestClient):
    resp = client.get("/api/v1/chart-patterns/results?pattern=triangle")
    assert resp.status_code == 404


def test_wishlist_requires_user(client: TestClient):
    with patch("app.api.v1.wishlists.WishlistService") as MockWish:
        inst = MagicMock()
        inst.resolve_user = AsyncMock(side_effect=PermissionError("No active user"))
        MockWish.return_value = inst
        resp = client.get("/api/v1/wishlists")
    assert resp.status_code == 401
