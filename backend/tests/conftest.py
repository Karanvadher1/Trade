"""Shared pytest configuration.

Automated tests must not place broker orders. UpstoxOrderService blocks placement
when PYTEST_CURRENT_TEST is set unless ALLOW_TEST_ORDERS=1 (not recommended).
Unit tests should mock OrderExecutionService._order_service instead.
"""
