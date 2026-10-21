"""Isolated Stock Consolidation Scanner module.

Does not alter NIFTY / option-chain / auto-trade paths.
"""

from app.services.consolidation.detector import ConsolidationDetector
from app.services.consolidation.scanner_service import ConsolidationScannerService

__all__ = ["ConsolidationDetector", "ConsolidationScannerService"]
