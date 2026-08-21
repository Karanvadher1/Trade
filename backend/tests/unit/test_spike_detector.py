"""Unit tests for spike detector (no DB)."""

from datetime import datetime, timedelta
from decimal import Decimal

from app.ml_data.spike_detector import SpikeDetector


def test_nifty_spike_triggers_on_points():
    d = SpikeDetector(
        nifty_points=10.0,
        nifty_window_sec=3.0,
        cooldown_sec=0.0,
    )
    t0 = datetime(2026, 8, 21, 10, 0, 0)
    assert (
        d.observe(
            instrument_key="NSE_INDEX|Nifty 50",
            symbol="NIFTY",
            price=Decimal("25000"),
            ts=t0,
            asset_kind="NIFTY",
        )
        is None
    )
    event = d.observe(
        instrument_key="NSE_INDEX|Nifty 50",
        symbol="NIFTY",
        price=Decimal("25012"),
        ts=t0 + timedelta(seconds=2),
        asset_kind="NIFTY",
        nifty_ltp=25012,
    )
    assert event is not None
    assert event.spike_direction == "up"
    assert event.change_pts == 12.0
    assert event.asset_kind == "NIFTY"


def test_option_spike_triggers_on_pct():
    d = SpikeDetector(
        option_pct=2.0,
        option_points=100.0,  # high so pct path fires
        option_window_sec=3.0,
        cooldown_sec=0.0,
    )
    t0 = datetime(2026, 8, 21, 10, 0, 0)
    d.observe(
        instrument_key="NSE_FO|CE",
        symbol="NIFTY25000CE",
        price=100.0,
        ts=t0,
        asset_kind="OPTION",
        option_type="CE",
    )
    event = d.observe(
        instrument_key="NSE_FO|CE",
        symbol="NIFTY25000CE",
        price=103.0,
        ts=t0 + timedelta(seconds=1),
        asset_kind="OPTION",
        option_type="CE",
        nifty_ltp=25000,
    )
    assert event is not None
    assert event.change_pct == 3.0
    assert event.option_type == "CE"


def test_cooldown_suppresses_duplicate():
    d = SpikeDetector(nifty_points=5.0, nifty_window_sec=5.0, cooldown_sec=30.0)
    t0 = datetime(2026, 8, 21, 10, 0, 0)
    d.observe(
        instrument_key="N",
        symbol="NIFTY",
        price=100.0,
        ts=t0,
        asset_kind="NIFTY",
    )
    first = d.observe(
        instrument_key="N",
        symbol="NIFTY",
        price=110.0,
        ts=t0 + timedelta(seconds=1),
        asset_kind="NIFTY",
    )
    second = d.observe(
        instrument_key="N",
        symbol="NIFTY",
        price=120.0,
        ts=t0 + timedelta(seconds=2),
        asset_kind="NIFTY",
    )
    assert first is not None
    assert second is None
