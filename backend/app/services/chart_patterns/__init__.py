"""Extensible chart-pattern screener layer.

Wraps existing consolidation detection without replacing it.
New patterns register via PatternRegistry.
"""

from app.services.chart_patterns.registry import PatternRegistry, get_pattern_registry

__all__ = ["PatternRegistry", "get_pattern_registry"]
