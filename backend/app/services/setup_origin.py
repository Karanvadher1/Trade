"""Distinguish strategy-detected setups from manual breakout orders."""

from uuid import UUID

from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType


def is_ephemeral_manual_nifty_setup(setup: TradeSetup) -> bool:
    """Market-bar / ad-hoc manual orders use a single price for high and low."""
    return (
        setup.asset_type == AssetType.NIFTY
        and setup.symbol == "NIFTY"
        and setup.setup_high == setup.setup_low
    )


def is_manual_option_setup(setup: TradeSetup) -> bool:
    """Manual execute-breakout creates a synthetic option setup at entry price."""
    return (
        setup.asset_type == AssetType.OPTION
        and setup.setup_high == setup.setup_low
    )


def strategy_nifty_setup(setup: TradeSetup) -> bool:
    """NIFTY setups the live strategy engine should track."""
    if setup.asset_type != AssetType.NIFTY or setup.symbol != "NIFTY":
        return False
    return not is_ephemeral_manual_nifty_setup(setup)


def notify_strategy_setup_consumed(
    setup_id: UUID | None,
    direction: str,
    *,
    force: bool = False,
) -> None:
    """Clear in-memory strategy pipeline when a direction is traded manually."""
    from app.app_state import get_app_state
    from app.core.domain.enums import Direction

    state = get_app_state()
    if not state or not state.market_monitor:
        return
    engine = state.market_monitor.strategy_engine
    dir_enum = Direction(direction)
    current = (
        engine._state.nifty_ce_setup
        if dir_enum == Direction.CE
        else engine._state.nifty_pe_setup
    )
    if not force:
        if current is None:
            return
        if setup_id is not None and current.id != setup_id:
            return
    engine.release_setup_pipeline(dir_enum)
