#!/usr/bin/env python3
"""Backfill historical global Support & Resistance levels (30m, no look-ahead).

Use the project venv (not system python3 — it has an old SQLAlchemy):

  cd backend
  ./scripts/alembic.sh upgrade head
  ./scripts/backfill_sr.sh
  # or:
  .venv/bin/python -m scripts.backfill_support_resistance
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("backfill_sr")


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill versioned global S/R levels")
    parser.parse_args(argv)

    from app.config import get_settings
    from app.infrastructure.database.session import async_session_factory
    from app.services.sr_level_service import SRLevelService

    settings = get_settings()
    async with async_session_factory() as session:
        service = SRLevelService(session, symbol=settings.nifty_symbol)
        g = await service.backfill_global()
        logger.info("Global backfill levels written/seen: %d", g)
        await session.commit()
    print(f"done global_levels={g}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
