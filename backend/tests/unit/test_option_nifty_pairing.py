"""NIFTY setups must not pair with the opposite option leg."""

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType, Direction, SetupStatus
from app.services.auto_buy_checklist import (
    build_auto_buy_checklist,
    matching_option_setup,
)


def _nifty(direction: Direction, *, confirmed_at: datetime) -> TradeSetup:
    return TradeSetup(
        id=uuid4(),
        direction=direction,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        timeframe="1m",
        setup_high=Decimal("23685"),
        setup_low=Decimal("23670"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        confirmed_at=confirmed_at,
    )


def _option(
    direction: Direction,
    symbol: str,
    *,
    confirmed_at: datetime,
) -> TradeSetup:
    return TradeSetup(
        id=uuid4(),
        direction=direction,
        asset_type=AssetType.OPTION,
        symbol=symbol,
        instrument_key="NSE_FO|x",
        timeframe="1m",
        setup_high=Decimal("80"),
        setup_low=Decimal("70"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        confirmed_at=confirmed_at,
    )


def test_pe_nifty_rejects_ce_symbol_even_if_direction_field_is_pe():
    now = datetime.utcnow()
    nifty = _nifty(Direction.PE, confirmed_at=now)
    # Legacy bad scan: PE direction on a CE contract.
    bad = _option(
        Direction.PE,
        "NIFTY 23650 CE 08 SEP 26",
        confirmed_at=now - timedelta(minutes=1),
    )
    good = _option(
        Direction.PE,
        "NIFTY 23700 PE 08 SEP 26",
        confirmed_at=now - timedelta(minutes=2),
    )
    assert matching_option_setup(nifty, [bad, good]) == good


def test_stale_option_before_nifty_does_not_complete_checklist():
    """Incomplete PE must not pair with an old option breakout from earlier."""
    now = datetime.utcnow()
    nifty = _nifty(Direction.PE, confirmed_at=now)
    nifty.detected_at = now  # same as confirm — no long pending window
    stale = _option(
        Direction.PE,
        "NIFTY 23700 PE 08 SEP 26",
        confirmed_at=now - timedelta(minutes=45),
    )
    assert matching_option_setup(nifty, [stale]) is None
    checklist = build_auto_buy_checklist(
        nifty_setup=nifty,
        option_setups=[stale],
        signal=None,
        sr_levels=[],
        has_open_position=False,
    )
    by_id = {row["id"]: row for row in checklist}
    assert by_id["option_breakout"]["done"] is False


def test_option_confirmed_while_nifty_pending_still_pairs():
    """Option may break during NIFTY pending wait — must still dual-confirm."""
    now = datetime.utcnow()
    nifty = _nifty(Direction.CE, confirmed_at=now - timedelta(minutes=2))
    nifty.detected_at = now - timedelta(minutes=40)  # setup formed earlier
    option = _option(
        Direction.CE,
        "NIFTY 23650 CE 08 SEP 26",
        confirmed_at=now - timedelta(minutes=15),  # 13 min before NIFTY break
    )
    assert matching_option_setup(nifty, [option]) is option
    checklist = build_auto_buy_checklist(
        nifty_setup=nifty,
        option_setups=[option],
        signal=None,
        sr_levels=[],
        has_open_position=False,
        nifty_ltp=Decimal("23690"),
    )
    by_id = {row["id"]: row for row in checklist}
    assert by_id["nifty_breakout"]["done"] is True
    assert by_id["option_breakout"]["done"] is True


def test_latest_dual_ready_prefers_complete_ce_over_incomplete_pe():
    from app.services.auto_buy_checklist import latest_dual_ready_setup

    now = datetime.utcnow()
    pe_nifty = _nifty(Direction.PE, confirmed_at=now - timedelta(minutes=2))
    # PE option never confirmed for this event (stale only).
    pe_stale = _option(
        Direction.PE,
        "NIFTY 23550 PE 15 SEP 26",
        confirmed_at=now - timedelta(minutes=40),
    )
    ce_nifty = _nifty(Direction.CE, confirmed_at=now)
    ce_opt = _option(
        Direction.CE,
        "NIFTY 23500 CE 15 SEP 26",
        confirmed_at=now - timedelta(minutes=1),
    )
    latest = latest_dual_ready_setup(
        [pe_nifty, ce_nifty],
        [pe_stale, ce_opt],
    )
    assert latest is ce_nifty


def test_ce_checklist_not_done_when_only_pe_option_exists():
    now = datetime.utcnow()
    nifty = _nifty(Direction.CE, confirmed_at=now)
    pe_only = _option(
        Direction.PE,
        "NIFTY 23700 PE 08 SEP 26",
        confirmed_at=now,
    )
    checklist = build_auto_buy_checklist(
        nifty_setup=nifty,
        option_setups=[pe_only],
        signal=None,
        sr_levels=[],
        has_open_position=False,
    )
    by_id = {row["id"]: row for row in checklist}
    assert by_id["nifty_breakout"]["done"] is True
    assert by_id["option_breakout"]["done"] is False
