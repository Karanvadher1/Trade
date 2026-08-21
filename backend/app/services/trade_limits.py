"""Helpers for daily trade limits — sandbox/paper trades do not count."""


def is_sandbox_execution_metadata(
    metadata: dict | None,
    order_id: str | None = None,
) -> bool:
    """Return True when an execution is paper/sandbox and not a live broker trade."""
    if metadata:
        if metadata.get("sandbox") or metadata.get("paper_trading"):
            return True
    if order_id and (order_id.startswith("MOCK-") or order_id.startswith("LIMIT-MOCK-")):
        return True
    return False
