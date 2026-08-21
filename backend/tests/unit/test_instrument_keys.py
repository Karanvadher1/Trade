import pytest

from app.infrastructure.upstox.instrument_keys import (
    filter_api_instrument_keys,
    instrument_key_from_contract,
    is_synthetic_nifty_option_key,
    normalize_instrument_key,
    require_api_instrument_key,
    trading_symbol_from_contract,
)


def test_normalize_instrument_key():
    assert normalize_instrument_key("NSE_FO:50570") == "NSE_FO|50570"


def test_is_synthetic_nifty_option_key():
    assert is_synthetic_nifty_option_key("NSE_FO|NIFTY26JUN23300CE") is True
    assert is_synthetic_nifty_option_key("NSE_FO|BANKNIFTY26JUN48000CE") is True
    assert is_synthetic_nifty_option_key("NSE_FO|50570") is False
    assert is_synthetic_nifty_option_key("NSE_INDEX|Nifty 50") is False
    assert is_synthetic_nifty_option_key("") is True


def test_instrument_key_from_contract():
    row = {
        "instrument_key": "NSE_FO|50570",
        "trading_symbol": "NIFTY 23300 CE 16 JUN 26",
    }
    assert instrument_key_from_contract(row) == "NSE_FO|50570"
    assert (
        instrument_key_from_contract({"exchange_token": "50575"})
        == "NSE_FO|50575"
    )


def test_trading_symbol_from_contract():
    row = {"trading_symbol": "NIFTY 23400 PE 16 JUN 26"}
    assert trading_symbol_from_contract(row, fallback="X") == "NIFTY 23400 PE 16 JUN 26"


def test_filter_api_instrument_keys():
    keys = filter_api_instrument_keys(
        [
            "NSE_INDEX|Nifty 50",
            "NSE_FO|NIFTY26JUN23300CE",
            "NSE_FO|50570",
            "NSE_FO|50570",
        ]
    )
    assert keys == ["NSE_INDEX|Nifty 50", "NSE_FO|50570"]


def test_require_api_instrument_key_rejects_synthetic():
    with pytest.raises(ValueError, match="synthetic"):
        require_api_instrument_key("NSE_FO|NIFTY26JUN23300CE")

    assert require_api_instrument_key("NSE_FO|50570") == "NSE_FO|50570"
