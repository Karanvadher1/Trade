"""Scan NIFTY / option candles for CE/PE trade setups (chart overlay + live validation)."""

from datetime import datetime
from decimal import Decimal
from re import search as re_search
from uuid import uuid5, UUID

from app.core.domain.entities.candle import Candle, OptionCandle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType, Direction, SetupStatus
from app.services.candle_service import ChartCandlePoint
from app.strategy.candle_analyzer import (
    CandleAnalyzer,
    is_strict_green,
    is_strict_red,
)
from app.strategy.ce_strategy import CEConfirmationChecker, CESetupDetector
from app.strategy.pe_strategy import PEConfirmationChecker, PESetupDetector

# Stable IDs for scanned setups (overlay / available-trade keys survive refresh).
_SCANNED_SETUP_NS = UUID("a1b2c3d4-e5f6-7890-abcd-ef1234567890")


def option_direction_from_symbol(symbol: str | None) -> Direction | None:
    """Infer CE/PE from option symbol text (spaced or compact)."""
    text = (symbol or "").strip().upper()
    if not text:
        return None
    has_pe = bool(re_search(r"\bPE\b", text)) or text.endswith("PE")
    has_ce = bool(re_search(r"\bCE\b", text)) or text.endswith("CE")
    if has_pe and not has_ce:
        return Direction.PE
    if has_ce and not has_pe:
        return Direction.CE
    # Compact symbols end with CE/PE; prefer the trailing token.
    if text.endswith("PE"):
        return Direction.PE
    if text.endswith("CE"):
        return Direction.CE
    return None


def _stable_scanned_setup_id(setup: TradeSetup) -> UUID:
    """Unique trade id per breakout event (levels + confirmation time).

    A 10:00 breakout and an 11:00 retest at similar levels get different ids so
    the later trade can buy after the earlier Target/SL completes.

    Do not include detected_at — scanners default it to wall-clock ``utcnow``,
    which made ids change on every overlay refresh and revived dismissed cards.
    """
    conf = setup.confirmed_at.isoformat() if setup.confirmed_at else ""
    return uuid5(
        _SCANNED_SETUP_NS,
        f"{setup.symbol}|{setup.timeframe}|{setup.direction.value}|"
        f"{setup.setup_high}|{setup.setup_low}|{conf}",
    )


def _setup_predicate(setup: TradeSetup):
    """Color predicate for the setup run.

    NIFTY CE/PE: same-color candles count (including same-color dojis).
    Opposite color or flat breaks the run — body size does not matter.
    OPTION: true red/green; any-color tiny dojis are separate slots via allow_tiny_doji.
    """
    if setup.asset_type == AssetType.OPTION:
        # Option premiums (CE or PE) compress on red runs then break up.
        return lambda c: c.is_red
    if setup.direction == Direction.CE:
        return is_strict_red
    return is_strict_green


def _breakout_checker(setup: TradeSetup):
    analyzer = CandleAnalyzer()
    if setup.asset_type == AssetType.OPTION or setup.direction == Direction.CE:
        return CEConfirmationChecker(analyzer)
    return PEConfirmationChecker(analyzer)


def _prices_equal(a, b) -> bool:
    """Compare OHLC levels with 1-paise tolerance (DB Numeric vs live Decimals)."""
    return abs(Decimal(str(a)) - Decimal(str(b))) <= Decimal("0.01")


def _run_color_count(run: list[Candle], predicate) -> int:
    return sum(1 for c in run if predicate(c))


def _run_matches_setup(run: list[Candle], setup: TradeSetup, needed: int) -> bool:
    if len(run) < needed:
        return False
    predicate = _setup_predicate(setup)
    if setup.asset_type == AssetType.OPTION:
        if _run_color_count(run, predicate) < CandleAnalyzer.MIN_OPTION_COLOR_CANDLES:
            return False
    else:
        # NIFTY: every bar must be same color (red CE / green PE), dojis OK if same color.
        if len(run) < CandleAnalyzer.MIN_SETUP_CANDLES:
            return False
        if any(not predicate(c) for c in run):
            return False
    rh = max(c.high for c in run)
    rl = min(c.low for c in run)
    return _prices_equal(rh, setup.setup_high) and _prices_equal(rl, setup.setup_low)


def _belongs_in_option_run(candle: Candle, predicate) -> bool:
    return bool(predicate(candle) or candle.is_tiny_doji)


def _consecutive_run_before_index(
    candles: list[Candle],
    end_idx: int,
    predicate,
    *,
    allow_tiny_doji: bool = False,
) -> list[Candle]:
    run: list[Candle] = []
    for i in range(end_idx, -1, -1):
        c = candles[i]
        if predicate(c) or (allow_tiny_doji and c.is_tiny_doji):
            run.insert(0, c)
        else:
            break
    if allow_tiny_doji and _run_color_count(run, predicate) < CandleAnalyzer.MIN_OPTION_COLOR_CANDLES:
        return []
    if not allow_tiny_doji:
        # NIFTY path: same-color only (predicate already includes same-color dojis).
        if any(not predicate(c) for c in run):
            return []
        if len(run) < CandleAnalyzer.MIN_SETUP_CANDLES:
            return []
    return run


def setup_candle_subset(candles: list[Candle], setup: TradeSetup) -> list[Candle]:
    """Consecutive setup-color candles whose high/low match this setup exactly.

    Never invent a span for stale or mismatched high/low — chart lines must
    only attach to the run that produced the setup range.

    NIFTY: 3+ consecutive same-color candles (same-color dojis count).
    OPTION: tiny dojis (body_ratio ≤ 10%) may sit in any slot
    (e.g. red-doji-red, red-red-doji, doji-red-red).
    """
    if not candles:
        return []

    predicate = _setup_predicate(setup)
    needed = max(int(setup.candle_count or 0), CandleAnalyzer.MIN_SETUP_CANDLES)
    allow_doji = setup.asset_type == AssetType.OPTION
    matched: list[Candle] = []
    run: list[Candle] = []

    for c in candles:
        if allow_doji and _belongs_in_option_run(c, predicate):
            run.append(c)
        elif not allow_doji and predicate(c):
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
    if not breakout:
        return None
    return _utc_naive(breakout.timestamp)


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

    setup = result.setup
    setup.asset_type = asset_type
    setup.symbol = symbol
    predicate = _setup_predicate(setup)
    allow_doji = asset_type == AssetType.OPTION
    run = _consecutive_run_before_index(
        candles,
        end_idx,
        predicate,
        allow_tiny_doji=allow_doji,
    )
    if not run or run[-1].timestamp != candles[end_idx].timestamp:
        return None

    if asset_type == AssetType.NIFTY:
        # Hard gate: 3+ same-color candles (same-color dojis OK; opposite/flat not).
        if len(run) < CandleAnalyzer.MIN_SETUP_CANDLES:
            return None
        if any(not predicate(c) for c in run):
            return None
        setup.setup_high = max(c.high for c in run)
        setup.setup_low = min(c.low for c in run)
        setup.candle_count = len(run)
    else:
        setup.candle_count = max(setup.candle_count, len(run))

    # Anchor detection to the setup candle run (not wall clock) so overlay ids stay stable.
    setup.detected_at = _utc_naive(run[0].timestamp)
    for j in range(end_idx + 1, len(candles)):
        if checker.check_breakout(candles[j], setup).confirmed:
            setup.confirm(at=_utc_naive(candles[j].timestamp))
            setup.id = _stable_scanned_setup_id(setup)
            return setup
    return None


def scan_session_confirmed_setups(
    candles: list[Candle],
    timeframe: str,
    *,
    symbol: str = "NIFTY",
    asset_type: AssetType = AssetType.NIFTY,
    directions: tuple[Direction, ...] | None = None,
) -> list[TradeSetup]:
    """Scan full session history for every completed setup → breakout sequence.

    Returns all matches (not only the latest per direction) so earlier setups
    like a noon PE that broke later still appear on overlay / available trades.

    For option candles, pass ``directions=(CE,)`` or ``(PE,)`` so a CE premium
    chart is never labeled as a PE setup (and vice versa).
    """
    if len(candles) < CandleAnalyzer.MIN_SETUP_CANDLES + 1:
        return []

    dirs = directions or (Direction.CE, Direction.PE)
    found: list[TradeSetup] = []
    for end_idx in range(2, len(candles)):
        for direction in dirs:
            setup = _try_confirm_at_end(
                candles,
                end_idx,
                timeframe,
                direction,
                symbol=symbol,
                asset_type=asset_type,
            )
            if setup:
                found.append(setup)
    return _dedupe_setups_by_levels(found)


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


def _setup_level_key(setup: TradeSetup) -> tuple:
    return (
        setup.direction.value,
        str(setup.setup_high),
        str(setup.setup_low),
        setup.timeframe,
        setup.symbol,
    )


def _dedupe_setups_by_levels(setups: list[TradeSetup]) -> list[TradeSetup]:
    """One row per direction+levels; keep the most recently confirmed."""
    best: dict[tuple, TradeSetup] = {}
    for setup in setups:
        key = _setup_level_key(setup)
        existing = best.get(key)
        if existing is None or _setup_recency_key(setup) > _setup_recency_key(existing):
            best[key] = setup
    return list(best.values())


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


def all_candle_grounded_setups(
    setups: list[TradeSetup],
    candles: list[Candle],
) -> list[TradeSetup]:
    """All grounded setups (deduped by levels) — used for overlay / available trades."""
    grounded = [s for s in setups if setup_matches_candles(candles, s)]
    return _dedupe_setups_by_levels(grounded)


def scan_nifty_setups(candles: list[Candle], timeframe: str) -> list[TradeSetup]:
    """Alias: scan entire session for confirmed breakouts (not only chart tail)."""
    return scan_session_confirmed_setups(candles, timeframe)


def option_rows_to_candles(rows: list[OptionCandle]) -> list[Candle]:
    """Convert stored option OHLC rows to domain candles (oldest first)."""
    ordered = sorted(rows, key=lambda r: r.timestamp)
    return [
        Candle(
            symbol=r.option_symbol,
            timeframe=r.timeframe,
            timestamp=r.timestamp,
            open=r.open,
            high=r.high,
            low=r.low,
            close=r.close,
            volume=r.volume,
        )
        for r in ordered
    ]


def scan_option_setups_from_candles(
    candles: list[Candle],
    timeframe: str,
    *,
    symbol: str,
    instrument_key: str,
) -> list[TradeSetup]:
    """Scan option session candles for confirmed setup→breakout sequences.

    Only the detector matching the option type (CE or PE) is used — scanning
    both on a CE chart produced PE-labeled setups that paired with NIFTY PE
    and caused the system to buy the wrong leg.

    Both CE and PE option legs use the long-premium pattern (red run → break
    above). Direction is taken from the contract symbol, not candle polarity.
    """
    opt_dir = option_direction_from_symbol(symbol)
    directions = (opt_dir,) if opt_dir is not None else (Direction.CE, Direction.PE)
    found = scan_session_confirmed_setups(
        candles,
        timeframe,
        symbol=symbol,
        asset_type=AssetType.OPTION,
        directions=directions,
    )
    for setup in found:
        setup.instrument_key = instrument_key
        setup.asset_type = AssetType.OPTION
        if opt_dir is not None:
            setup.direction = opt_dir
    return found


async def reconcile_pending_setups(
    setup_repo,
    candles: list[Candle],
    timeframe: str,
    *,
    option_candles_by_key: dict[str, list[Candle]] | None = None,
) -> list[TradeSetup]:
    """Confirm pending DB setups when breakout candle exists in history."""
    newly_confirmed: list[TradeSetup] = []
    opt_map = option_candles_by_key or {}
    for setup in await setup_repo.get_pending_setups(timeframe):
        if setup.status != SetupStatus.PENDING:
            continue
        if setup.asset_type == AssetType.NIFTY:
            if setup.symbol != "NIFTY":
                continue
            scan_candles = candles
        elif setup.asset_type == AssetType.OPTION:
            key = setup.instrument_key
            if not key:
                continue
            scan_candles = opt_map.get(key)
            if not scan_candles:
                continue
        else:
            continue
        subset = setup_candle_subset(scan_candles, setup)
        breakout = find_breakout_candle(setup, scan_candles, subset)
        if breakout:
            setup.confirm(at=_utc_naive(breakout.timestamp))
            await setup_repo.update(setup)
            newly_confirmed.append(setup)
    return newly_confirmed
