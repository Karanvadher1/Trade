"""Scan NIFTY / option candles for CE/PE trade setups (chart overlay + live validation)."""

from datetime import datetime
from decimal import Decimal

from app.core.domain.entities.candle import Candle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType, Direction, SetupStatus
from app.services.candle_service import ChartCandlePoint
from app.strategy.candle_analyzer import CandleAnalyzer
from app.strategy.ce_strategy import CEConfirmationChecker, CESetupDetector
from app.strategy.pe_strategy import PEConfirmationChecker, PESetupDetector


def _setup_predicate(setup: TradeSetup):
    if setup.direction == Direction.CE:
        return lambda c: c.is_red
    return lambda c: c.is_green


def _breakout_checker(setup: TradeSetup):
    analyzer = CandleAnalyzer()
    if setup.direction == Direction.CE:
        return CEConfirmationChecker(analyzer)
    return PEConfirmationChecker(analyzer)


def _prices_equal(a, b) -> bool:
    """Compare OHLC levels with 1-paise tolerance (DB Numeric vs live Decimals)."""
    return abs(Decimal(str(a)) - Decimal(str(b))) <= Decimal("0.01")


def _run_matches_setup(run: list[Candle], setup: TradeSetup, needed: int) -> bool:
    if len(run) < needed:
        return False
    rh = max(c.high for c in run)
    rl = min(c.low for c in run)
    return _prices_equal(rh, setup.setup_high) and _prices_equal(rl, setup.setup_low)


def _consecutive_run_before_index(
    candles: list[Candle], end_idx: int, predicate
) -> list[Candle]:
    run: list[Candle] = []
    for i in range(end_idx, -1, -1):
        if predicate(candles[i]):
            run.insert(0, candles[i])
        else:
            break
    return run


def setup_candle_subset(candles: list[Candle], setup: TradeSetup) -> list[Candle]:
    """Consecutive setup-color candles whose high/low match this setup exactly.

    Never invent a span for stale or mismatched high/low — chart lines must
    only attach to the run that produced the setup range.
    """
    if not candles:
        return []

    predicate = _setup_predicate(setup)
    needed = max(int(setup.candle_count or 0), CandleAnalyzer.MIN_SETUP_CANDLES)
    matched: list[Candle] = []
    run: list[Candle] = []

    for c in candles:
        if predicate(c):
            run.append(c)
        else:
            if _run_matches_setup(run, setup, needed):
                matched = list(run)
            run = []

    if _run_matches_setup(run, setup, needed):
        matched = list(run)

    return matched


def setup_matches_candles(candles: list[Candle], setup: TradeSetup) -> bool:
    """True when setup high/low still exist as a consecutive color run."""
    return bool(setup_candle_subset(candles, setup))


def _norm_ts(ts: str) -> str:
    return ts.replace("+00:00", "Z").replace("Z", "").split(".")[0]


def _chart_time_lookup(chart_points: list[ChartCandlePoint]) -> dict[str, int]:
    by_ts: dict[str, int] = {}
    for p in chart_points:
        if p.timestamp:
            by_ts[_norm_ts(p.timestamp)] = p.time
    return by_ts


def candle_chart_time(candle: Candle, chart_points: list[ChartCandlePoint]) -> int | None:
    key = _norm_ts(candle.timestamp.isoformat())
    return _chart_time_lookup(chart_points).get(key)


def _utc_naive(ts: datetime) -> datetime:
    if ts.tzinfo is not None:
        from zoneinfo import ZoneInfo

        return ts.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    return ts


def breakout_timestamp(setup: TradeSetup, candles: list[Candle]) -> datetime | None:
    """Wall-clock time of the first candle that confirmed the breakout."""
    subset = setup_candle_subset(candles, setup)
    breakout = find_breakout_candle(setup, candles, subset)
    return breakout.timestamp if breakout else None


def find_breakout_candle(
    setup: TradeSetup, candles: list[Candle], subset: list[Candle]
) -> Candle | None:
    """First candle after the setup sequence that confirms breakout."""
    if not subset or not candles:
        return None

    last_setup_ts = subset[-1].timestamp
    last_idx = -1
    for i in range(len(candles) - 1, -1, -1):
        if candles[i].timestamp == last_setup_ts:
            last_idx = i
            break
    if last_idx < 0:
        last_idx = len(candles) - len(subset)

    checker = _breakout_checker(setup)
    for c in candles[last_idx + 1 :]:
        if checker.check_breakout(c, setup).confirmed:
            return c
    return None


def setup_line_time_range(
    setup: TradeSetup,
    candles: list[Candle],
    chart_points: list[ChartCandlePoint],
) -> tuple[int | None, int | None]:
    """Line spans first setup candle → breakout candle (confirmed setups only)."""
    if setup.status != SetupStatus.CONFIRMED:
        return None, None

    subset = setup_candle_subset(candles, setup)
    if not subset or not chart_points:
        return None, None

    start_t = candle_chart_time(subset[0], chart_points)
    if start_t is None:
        return None, None

    breakout = find_breakout_candle(setup, candles, subset)
    if breakout is None:
        return None, None

    end_t = candle_chart_time(breakout, chart_points)
    if end_t is None:
        times = [
            t
            for c in subset
            if (t := candle_chart_time(c, chart_points)) is not None
        ]
        end_t = max(times) if times else None

    if end_t is None:
        return start_t, None
    if end_t < start_t:
        end_t = start_t
    return start_t, end_t


def _try_confirm_at_end(
    candles: list[Candle],
    end_idx: int,
    timeframe: str,
    direction: Direction,
    *,
    symbol: str = "NIFTY",
    asset_type: AssetType = AssetType.NIFTY,
) -> TradeSetup | None:
    """If a setup completes at end_idx and breaks out later, return confirmed setup."""
    prefix = candles[: end_idx + 1]
    analyzer = CandleAnalyzer()
    if direction == Direction.CE:
        result = CESetupDetector(analyzer).detect_setup(prefix, symbol, timeframe)
        checker = CEConfirmationChecker(analyzer)
    else:
        result = PESetupDetector(analyzer).detect_setup(prefix, symbol, timeframe)
        checker = PEConfirmationChecker(analyzer)

    if not result.setup:
        return None

    predicate = _setup_predicate(result.setup)
    run = _consecutive_run_before_index(candles, end_idx, predicate)
    if not run or run[-1].timestamp != candles[end_idx].timestamp:
        return None

    setup = result.setup
    setup.asset_type = asset_type
    setup.symbol = symbol
    for j in range(end_idx + 1, len(candles)):
        if checker.check_breakout(candles[j], setup).confirmed:
            setup.confirm(at=_utc_naive(candles[j].timestamp))
            return setup
    return None


def scan_session_confirmed_setups(
    candles: list[Candle],
    timeframe: str,
    *,
    symbol: str = "NIFTY",
    asset_type: AssetType = AssetType.NIFTY,
) -> list[TradeSetup]:
    """Scan full session history for completed setup → breakout sequences."""
    if len(candles) < CandleAnalyzer.MIN_SETUP_CANDLES + 1:
        return []

    latest: dict[str, TradeSetup] = {}
    for end_idx in range(2, len(candles)):
        for direction in (Direction.CE, Direction.PE):
            setup = _try_confirm_at_end(
                candles,
                end_idx,
                timeframe,
                direction,
                symbol=symbol,
                asset_type=asset_type,
            )
            if setup:
                latest[direction.value] = setup
    return list(latest.values())


def _naive_utc(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        from zoneinfo import ZoneInfo

        return dt.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    return dt


def _setup_recency_key(setup: TradeSetup) -> tuple:
    """Sort key: prefer latest confirmed, then detected."""
    confirmed = _naive_utc(setup.confirmed_at or setup.detected_at)
    detected = _naive_utc(setup.detected_at)
    return (confirmed, detected)


def latest_setup_per_direction(setups: list[TradeSetup]) -> list[TradeSetup]:
    """Keep at most one setup per direction (CE / PE) — the most recent."""
    latest: dict[str, TradeSetup] = {}
    for setup in setups:
        key = setup.direction.value
        existing = latest.get(key)
        if existing is None or _setup_recency_key(setup) > _setup_recency_key(existing):
            latest[key] = setup
    return list(latest.values())


def latest_candle_grounded_setups(
    setups: list[TradeSetup],
    candles: list[Candle],
) -> list[TradeSetup]:
    """Per direction, keep the most recent setup whose high/low still match candles.

    Stale DB rows with orphaned high/low are dropped so chart lines use the
    session scan (or any other grounded setup) instead.
    """
    grounded = [s for s in setups if setup_matches_candles(candles, s)]
    return latest_setup_per_direction(grounded)


def scan_nifty_setups(candles: list[Candle], timeframe: str) -> list[TradeSetup]:
    """Alias: scan entire session for confirmed breakouts (not only chart tail)."""
    return scan_session_confirmed_setups(candles, timeframe)


async def reconcile_pending_setups(
    setup_repo,
    candles: list[Candle],
    timeframe: str,
) -> list[TradeSetup]:
    """Confirm pending DB setups when breakout candle exists in history."""
    newly_confirmed: list[TradeSetup] = []
    for setup in await setup_repo.get_pending_setups(timeframe):
        if setup.asset_type != AssetType.NIFTY or setup.symbol != "NIFTY":
            continue
        if setup.status != SetupStatus.PENDING:
            continue
        subset = setup_candle_subset(candles, setup)
        breakout = find_breakout_candle(setup, candles, subset)
        if breakout:
            setup.confirm(at=_utc_naive(breakout.timestamp))
            await setup_repo.update(setup)
            newly_confirmed.append(setup)
    return newly_confirmed
