"""Unit tests for chart-pattern validity helpers and registry."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app.services.chart_patterns.registry import get_pattern_registry
from app.services.chart_patterns.validity import (
    compute_pattern_valid_until,
    is_still_valid,
)


def test_registry_includes_consolidation():
    registry = get_pattern_registry()
    keys = list(registry.keys())
    assert "consolidation" in keys
    meta = registry.get("consolidation").get_meta()
    assert meta.name == "Consolidation"
    assert "15m" in meta.supported_timeframes


def test_pattern_valid_until_15m_bar():
    # Candle open 10:00 IST → valid until 10:15 IST
    ist = ZoneInfo("Asia/Kolkata")
    candle = datetime(2026, 9, 15, 10, 0, tzinfo=ist)  # Monday
    vu = compute_pattern_valid_until(candle, "15m")
    expected = datetime(2026, 9, 15, 10, 15, tzinfo=ist).astimezone(timezone.utc)
    assert vu == expected
    assert is_still_valid(vu, now=datetime(2026, 9, 15, 10, 10, tzinfo=ist))
    assert not is_still_valid(vu, now=datetime(2026, 9, 15, 10, 16, tzinfo=ist))


def test_pattern_valid_until_extends_over_weekend():
    ist = ZoneInfo("Asia/Kolkata")
    # Friday bar that would close after session end
    candle = datetime(2026, 9, 11, 15, 20, tzinfo=ist)  # Friday
    vu = compute_pattern_valid_until(candle, "15m")
    local = vu.astimezone(ist)
    assert local.weekday() < 5
    assert local.date() > candle.date()