import pytest

from app.services.lot_size import LotSizeService


class FakeMarketData:
    def __init__(self, contracts: list[dict] | None = None) -> None:
        self._contracts = contracts or []

    async def get_option_contracts(self, instrument_key: str) -> list[dict]:
        return self._contracts


@pytest.mark.asyncio
async def test_resolve_lot_size_from_contract():
    service = LotSizeService(
        FakeMarketData(
            [
                {
                    "instrument_key": "NSE_FO|NIFTY25JUN24500CE",
                    "lot_size": 65,
                }
            ]
        )
    )
    lot = await service.resolve("NSE_FO|NIFTY25JUN24500CE")
    assert lot == 65


@pytest.mark.asyncio
async def test_resolve_lot_size_default_when_missing():
    service = LotSizeService(FakeMarketData([]))
    lot = await service.resolve("NSE_FO|UNKNOWN")
    assert lot == 65


def test_units_from_lots():
    service = LotSizeService(FakeMarketData([]))
    assert service.units_from_lots(2, 65) == 130


def test_validate_units_rejects_non_multiple():
    service = LotSizeService(FakeMarketData([]))
    with pytest.raises(ValueError, match="multiple"):
        service.validate_units(80, 65)
