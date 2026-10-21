"""Merge nearby swing prices into Support/Resistance zones.

Swing clustering (``cluster_swings``) builds candidate levels from swing points.
Post-processing (``merge_nearby_levels``) collapses nearby / overlapping same-type
candidates into zones using zone-edge gaps (not just primary-price gaps).
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from statistics import median

from app.services.sr15m.types import LevelStatus, Sr15mLevel, SwingPoint

TWOPLACES = Decimal("0.01")


def _q(price: Decimal) -> Decimal:
    return price.quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def cluster_swings(
    swings: list[SwingPoint],
    *,
    is_resistance: bool,
    tolerance: Decimal,
    timeframe: str = "15m",
) -> list[Sr15mLevel]:
    """Group swings within ``tolerance`` points; level price = median of cluster."""
    if not swings:
        return []
    tol = max(Decimal("0.01"), Decimal(str(tolerance)))
    ordered = sorted(swings, key=lambda s: s.price)
    clusters: list[list[SwingPoint]] = []

    for swing in ordered:
        placed = False
        for cluster in clusters:
            prices = [s.price for s in cluster]
            ref = Decimal(str(median(prices)))
            if abs(swing.price - ref) <= tol:
                cluster.append(swing)
                placed = True
                break
        if not placed:
            clusters.append([swing])

    levels: list[Sr15mLevel] = []
    for cluster in clusters:
        prices = [s.price for s in cluster]
        level_price = _q(Decimal(str(median(prices))))
        timestamps = [s.timestamp for s in cluster]
        first_at = min(timestamps)
        last_at = max(timestamps)
        zone_low = _q(min(prices))
        zone_high = _q(max(prices))
        levels.append(
            Sr15mLevel(
                price=level_price,
                level_type="resistance" if is_resistance else "support",
                timeframe=timeframe,
                touch_count=len(cluster),
                source_swing_count=len(cluster),
                source_prices=list(prices),
                first_detected_at=first_at,
                last_touched_at=last_at,
                status=LevelStatus.ACTIVE,
                zone_low=zone_low,
                zone_high=zone_high,
            )
        )
    return levels


def _zone_bounds(lvl: Sr15mLevel) -> tuple[Decimal, Decimal]:
    lo = lvl.zone_low if lvl.zone_low is not None else lvl.price
    hi = lvl.zone_high if lvl.zone_high is not None else lvl.price
    if hi < lo:
        lo, hi = hi, lo
    return Decimal(str(lo)), Decimal(str(hi))


def _cluster_by_zone_gap(
    ordered: list[Sr15mLevel],
    tol: Decimal,
) -> list[list[Sr15mLevel]]:
    """Group levels when zones overlap or the gap between edges is ≤ ``tol``.

    Uses a running bucket high so chaining works:
    e.g. [1000–1005], [1008–1012], [1015–1020] with tol=5 all merge.
    """
    if not ordered:
        return []
    buckets: list[list[Sr15mLevel]] = [[ordered[0]]]
    _, bucket_hi = _zone_bounds(ordered[0])
    for lvl in ordered[1:]:
        lo, hi = _zone_bounds(lvl)
        gap = lo - bucket_hi
        if gap <= tol:
            buckets[-1].append(lvl)
            if hi > bucket_hi:
                bucket_hi = hi
        else:
            buckets.append([lvl])
            bucket_hi = hi
    return buckets


def _touch_weighted_prices(bucket: list[Sr15mLevel]) -> list[Decimal]:
    """Expand member prices by touch weight so denser reactions dominate the median."""
    weighted: list[Decimal] = []
    for b in bucket:
        prices = [Decimal(str(p)) for p in (b.source_prices or [b.price])]
        if not prices:
            prices = [Decimal(str(b.price))]
        touches = max(1, int(b.touch_count))
        if len(prices) >= touches:
            weighted.extend(prices)
            continue
        # Repeat prices to reflect touch_count when source list is sparse.
        for i in range(touches):
            weighted.append(prices[i % len(prices)])
    return weighted


def _representative_price(bucket: list[Sr15mLevel]) -> Decimal:
    """Accurate display price = touch-weighted median of source swing prices."""
    weighted = _touch_weighted_prices(bucket)
    if not weighted:
        return _q(bucket[0].price)
    return _q(Decimal(str(median(weighted))))


def _merge_zone_bucket(bucket: list[Sr15mLevel]) -> Sr15mLevel:
    """Collapse one same-type bucket into a single zone level.

    Strength / metadata policy
    --------------------------
    - Base record = strongest member (max strength_score, then touch_count).
    - Display ``price`` = touch-weighted median of source swings (reaction center).
    - ``zone_low`` / ``zone_high`` = full merged band.
    - ``touch_count`` = sum of member touches (combined market interest).
    - ``strength_score`` / ``volume_score`` = max across members, with a small
      bonus for each extra merged member (combined confirmation).
    - ``source_swing_count`` = sum; ``source_prices`` = union of member prices.
    - Timestamps span the full cluster (earliest first / latest last).
    """
    all_prices: list[Decimal] = []
    for b in bucket:
        all_prices.extend(b.source_prices or [b.price])
        if b.zone_low is not None:
            all_prices.append(b.zone_low)
        if b.zone_high is not None:
            all_prices.append(b.zone_high)

    zone_low = _q(min(all_prices))
    zone_high = _q(max(all_prices))
    primary = _representative_price(bucket)

    best = max(bucket, key=lambda l: (l.strength_score, l.touch_count))
    # Copy so we do not mutate the strongest member in-place across callers.
    merged = Sr15mLevel(
        price=primary,
        level_type=best.level_type,
        timeframe=best.timeframe,
        touch_count=sum(b.touch_count for b in bucket),
        strength_score=best.strength_score,
        status=best.status,
        first_detected_at=best.first_detected_at,
        last_touched_at=best.last_touched_at,
        volume_score=best.volume_score,
        source_swing_count=sum(b.source_swing_count for b in bucket),
        source_prices=list(all_prices),
        flipped_from=best.flipped_from,
        zone_low=zone_low,
        zone_high=zone_high,
    )

    extra = max(0, len(bucket) - 1)
    merged.strength_score = min(
        Decimal("100"),
        max(b.strength_score for b in bucket) + Decimal(str(5 * extra)),
    )
    merged.volume_score = max(b.volume_score for b in bucket)

    firsts = [b.first_detected_at for b in bucket if b.first_detected_at]
    lasts = [b.last_touched_at for b in bucket if b.last_touched_at]
    if firsts:
        merged.first_detected_at = min(firsts)
    if lasts:
        merged.last_touched_at = max(lasts)

    return merged


def merge_nearby_levels(
    levels: list[Sr15mLevel],
    *,
    tolerance: Decimal,
) -> list[Sr15mLevel]:
    """Post-process candidate levels into Support/Resistance zones.

    Support and resistance are clustered independently. Within each type,
    levels sorted by zone_low are grouped when zones overlap or the edge gap
    is ≤ ``tolerance``.

    Representative (display) price = touch-weighted median of source swings.
    Zone bounds preserve the full merged band.
    """
    if not levels:
        return []
    tol = max(Decimal("0.01"), Decimal(str(tolerance)))
    by_type: dict[str, list[Sr15mLevel]] = {"support": [], "resistance": []}
    for lvl in levels:
        by_type.setdefault(lvl.level_type, []).append(lvl)

    merged: list[Sr15mLevel] = []
    for _kind, group in by_type.items():
        if not group:
            continue
        ordered = sorted(group, key=lambda l: (_zone_bounds(l)[0], l.price))
        for bucket in _cluster_by_zone_gap(ordered, tol):
            merged.append(_merge_zone_bucket(bucket))
    return sorted(merged, key=lambda l: l.price)
