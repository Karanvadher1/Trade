"""Join recent spike events into a feature dict for ML."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


async def attach_spike_context(
    session,
    features: dict[str, Any],
    triggered_at: datetime | None,
    *,
    window_minutes: int = 5,
) -> dict[str, Any]:
    """Add spike_* fields from price_spike_events in the last N minutes."""
    out = dict(features)
    if triggered_at is None:
        out.setdefault("spike_nifty_count_5m", 0)
        out.setdefault("spike_option_count_5m", 0)
        out.setdefault("spike_nifty_max_abs_pts_5m", 0.0)
        out.setdefault("spike_option_max_abs_pct_5m", 0.0)
        out.setdefault("spike_aligned_with_direction", 0.0)
        return out

    try:
        from sqlalchemy import select

        from app.infrastructure.database.models import PriceSpikeEventModel
    except Exception:
        return out

    start = triggered_at - timedelta(minutes=window_minutes)
    result = await session.execute(
        select(PriceSpikeEventModel).where(
            PriceSpikeEventModel.detected_at >= start,
            PriceSpikeEventModel.detected_at <= triggered_at,
        )
    )
    spikes = result.scalars().all()
    nifty = [s for s in spikes if s.asset_kind == "NIFTY"]
    options = [s for s in spikes if s.asset_kind == "OPTION"]

    out["spike_nifty_count_5m"] = len(nifty)
    out["spike_option_count_5m"] = len(options)
    out["spike_nifty_max_abs_pts_5m"] = max(
        (abs(float(s.change_pts or 0)) for s in nifty), default=0.0
    )
    out["spike_option_max_abs_pct_5m"] = max(
        (abs(float(s.change_pct or 0)) for s in options), default=0.0
    )

    direction = str(out.get("direction") or "").upper()
    aligned = 0.0
    if direction == "CE":
        # Up spikes on NIFTY / CE support long CE
        if any(s.spike_direction == "up" for s in nifty):
            aligned = 1.0
        if any(s.option_type == "CE" and s.spike_direction == "up" for s in options):
            aligned = 1.0
        if any(s.spike_direction == "down" for s in nifty) and aligned == 0.0:
            aligned = -1.0
    elif direction == "PE":
        if any(s.spike_direction == "down" for s in nifty):
            aligned = 1.0
        if any(s.option_type == "PE" and s.spike_direction == "up" for s in options):
            aligned = 1.0
        if any(s.spike_direction == "up" for s in nifty) and aligned == 0.0:
            aligned = -1.0
    out["spike_aligned_with_direction"] = aligned
    return out
