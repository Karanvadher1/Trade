"""Pick a small set of chart-ready S/R lines from many candidate levels.

Keeps full detection untouched; chart overlay shows one primary support and
one primary resistance (optionally one secondary each) scored by
``strength − k × distance``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Sequence, TypeVar

ChartRole = Literal["primary", "secondary"]

T = TypeVar("T")


@dataclass(frozen=True)
class ChartSelection:
    level: object
    role: ChartRole
    score: float
    distance_points: float


def _as_float(value: object) -> float:
    return float(value)  # Decimal / int / float


def _strength_of(level: object) -> float:
    raw = getattr(level, "strength_score", None)
    if raw is None:
        raw = getattr(level, "strength", 0) or 0
    return _as_float(raw)


def _price_of(level: object) -> float:
    return _as_float(getattr(level, "price"))


def _is_support(level: object) -> bool:
    if hasattr(level, "is_support"):
        try:
            return bool(level.is_support)
        except Exception:
            pass
    lt = str(getattr(level, "level_type", "")).lower()
    return "support" in lt


def _is_resistance(level: object) -> bool:
    if hasattr(level, "is_resistance"):
        try:
            return bool(level.is_resistance)
        except Exception:
            pass
    lt = str(getattr(level, "level_type", "")).lower()
    return "resistance" in lt


def _status_ok(level: object) -> bool:
    status = getattr(level, "status", None)
    if status is None:
        return True
    value = status.value if hasattr(status, "value") else str(status)
    return value.lower() in {"active", "testing", "flipped"}


def chart_score(
    strength: float,
    distance_points: float,
    *,
    distance_penalty: float,
) -> float:
    return float(strength) - float(distance_penalty) * float(distance_points)


def _pick_side(
    candidates: list[tuple[object, float, float]],
    *,
    include_secondary: bool,
    secondary_max_distance: float,
    secondary_strength_ratio: float,
) -> list[ChartSelection]:
    """``candidates`` are (level, distance, score) already filtered & scored."""
    if not candidates:
        return []
    candidates.sort(key=lambda row: (-row[2], row[1]))
    primary_lvl, primary_dist, primary_score = candidates[0]
    out = [
        ChartSelection(
            level=primary_lvl,
            role="primary",
            score=primary_score,
            distance_points=primary_dist,
        )
    ]
    if not include_secondary or len(candidates) < 2:
        return out

    primary_strength = _strength_of(primary_lvl)
    for lvl, dist, score in candidates[1:]:
        if dist > secondary_max_distance:
            continue
        if _strength_of(lvl) < primary_strength * secondary_strength_ratio:
            continue
        out.append(
            ChartSelection(
                level=lvl,
                role="secondary",
                score=score,
                distance_points=dist,
            )
        )
        break
    return out


def select_chart_levels(
    levels: Sequence[T],
    current_price: float | Decimal,
    *,
    max_distance: float = 400.0,
    distance_penalty: float = 0.12,
    min_strength: float = 25.0,
    include_secondary: bool = True,
    secondary_max_distance: float = 150.0,
    secondary_strength_ratio: float = 0.7,
) -> list[ChartSelection]:
    """Select primary (+ optional secondary) support below / resistance above spot."""
    price = float(current_price)
    if not (price > 0) or not levels:
        return []

    supports: list[tuple[object, float, float]] = []
    resistances: list[tuple[object, float, float]] = []

    for level in levels:
        if not _status_ok(level):
            continue
        lvl_price = _price_of(level)
        strength = _strength_of(level)
        if strength < min_strength:
            continue
        dist = abs(lvl_price - price)
        if dist > max_distance:
            continue
        score = chart_score(strength, dist, distance_penalty=distance_penalty)

        if _is_support(level) and lvl_price < price:
            supports.append((level, dist, score))
        elif _is_resistance(level) and lvl_price > price:
            resistances.append((level, dist, score))

    return _pick_side(
        supports,
        include_secondary=include_secondary,
        secondary_max_distance=secondary_max_distance,
        secondary_strength_ratio=secondary_strength_ratio,
    ) + _pick_side(
        resistances,
        include_secondary=include_secondary,
        secondary_max_distance=secondary_max_distance,
        secondary_strength_ratio=secondary_strength_ratio,
    )


def chart_label_for(level: object, role: ChartRole) -> str:
    is_sup = _is_support(level)
    if role == "primary":
        return "15S" if is_sup else "15R"
    return "15S2" if is_sup else "15R2"
