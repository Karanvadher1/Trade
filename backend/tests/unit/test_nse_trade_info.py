"""Unit tests for NSE GetQuoteApi tradeInfo parsing."""

from __future__ import annotations

from app.services.consolidation.nse_quote import parse_trade_info


SAMPLE_PAYLOAD = {
    "equityResponse": [
        {
            "orderBook": {"lastPrice": 1254.3},
            "metaData": {
                "symbol": "RELIANCE",
                "companyName": "Reliance Industries Limited",
                "isinCode": "INE002A01018",
            },
            "tradeInfo": {
                "totalTradedVolume": 6925555,
                "totalTradedValue": 8686723636.5,
                "ffmc": 8449894689740.23,
                "faceValue": 10,
                "impactCost": 0.01,
                "deliveryToTradedQuantity": 59.64,
                "applicableMargin": 12.5,
                "issuedSize": 13532538722,
                "totalMarketCap": 16973863319004.6,
                "lastPrice": 1254.3,
            },
        }
    ]
}


def test_parse_trade_info_company_market_cap():
    info = parse_trade_info(SAMPLE_PAYLOAD, symbol="RELIANCE")
    assert info.symbol == "RELIANCE"
    assert info.total_market_cap == 16973863319004.6
    assert info.total_market_cap_cr is not None
    assert abs(info.total_market_cap_cr - 1_697_386.33190046) < 1e-4
    assert info.free_float_market_cap_cr is not None
    assert abs(info.traded_volume_lakhs - 69.25555) < 1e-6
    assert abs(info.traded_value_cr - 868.67236365) < 1e-6
    assert info.face_value == 10
    assert info.impact_cost == 0.01
    assert info.applicable_margin_rate == 12.5
    assert info.delivery_to_traded_qty_pct == 59.64


def test_parse_trade_info_missing_returns_empty_fields():
    info = parse_trade_info({}, symbol="ABC")
    assert info.symbol == "ABC"
    assert info.total_market_cap is None
    assert info.traded_volume_lakhs is None


def test_api_dict_has_display_fields():
    info = parse_trade_info(SAMPLE_PAYLOAD, symbol="RELIANCE")
    d = info.to_api_dict()
    assert "traded_volume_lakhs" in d
    assert "total_market_cap_cr" in d
    assert "free_float_market_cap_cr" in d
    assert "applicable_margin_rate" in d
    assert "delivery_to_traded_qty_pct" in d
