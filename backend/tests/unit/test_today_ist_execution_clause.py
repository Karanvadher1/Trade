"""IST calendar-day filter for same-option rebuy guards."""

from sqlalchemy.dialects import postgresql

from app.infrastructure.database.repositories.trade_repository import TradeSignalRepository


def test_today_ist_clause_uses_single_zone_conversion():
    """Morning IST fills must count as today — no UTC-then-IST double shift."""
    repo = TradeSignalRepository(session=None)  # type: ignore[arg-type]
    compiled = repo._today_ist_execution_clause().compile(
        dialect=postgresql.dialect()
    )
    sql = str(compiled)
    params = compiled.params
    # Single conversion per side: timezone(<IST>, executed_at|now())
    assert sql.count("timezone(") == 2
    assert "timezone(timezone(" not in sql.replace(" ", "")
    assert list(params.values()).count("Asia/Kolkata") == 2
