#!/usr/bin/env python3
"""Train trade-success model from labeled snapshots.

Usage:
  cd backend && python -m scripts.train_trade_model
"""

from __future__ import annotations

import asyncio
import json
import sys


async def main() -> int:
    from app.infrastructure.database.session import async_session_factory
    from app.ml_model.predictor import invalidate_predictor_cache
    from app.ml_model.trainer import train_from_database

    async with async_session_factory() as session:
        try:
            metrics = await train_from_database(session)
        except ValueError as exc:
            print(f"Cannot train yet: {exc}", file=sys.stderr)
            return 1
    invalidate_predictor_cache()
    print(json.dumps(metrics, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
