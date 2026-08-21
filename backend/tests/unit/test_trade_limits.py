from app.services.trade_limits import is_sandbox_execution_metadata


def test_sandbox_metadata_flag():
    assert is_sandbox_execution_metadata({"sandbox": True}, "UPSTOX-123")
    assert is_sandbox_execution_metadata({"paper_trading": True}, "UPSTOX-123")


def test_mock_order_ids_are_sandbox():
    assert is_sandbox_execution_metadata(None, "MOCK-ABCD1234")
    assert is_sandbox_execution_metadata(None, "LIMIT-MOCK-ABCD1234")


def test_live_execution_is_not_sandbox():
    assert not is_sandbox_execution_metadata({"broker_status": "placed"}, "2406123456")
    assert not is_sandbox_execution_metadata(None, "2406123456")
