from functools import lru_cache

from app.config import get_settings
from app.filters.atr_filter import ATRFilter
from app.filters.breadth_filter import MarketBreadthFilter
from app.filters.ema_filter import EMATrendFilter
from app.filters.sr_distance_filter import SRDistanceFilter
from app.filters.vix_filter import VIXFilter
from app.filters.volume_filter import VolumeFilter
from app.filters.vwap_filter import VWAPFilter
from app.infrastructure.notifications.browser import BrowserNotificationChannel
from app.infrastructure.notifications.desktop import DesktopNotificationChannel
from app.infrastructure.notifications.telegram import TelegramNotificationChannel
from app.infrastructure.upstox.auth import UpstoxAuthService
from app.infrastructure.upstox.client import UpstoxClient
from app.infrastructure.upstox.market_data import UpstoxMarketDataService
from app.infrastructure.upstox.orders import UpstoxOrderService
from app.services.filter_registry import FilterRegistry
from app.services.lot_size import LotSizeService
from app.services.option_resolver import OptionResolverService
from app.services.option_selector import OptionSelectorService
from app.services.risk_manager import RiskManagerService


@lru_cache
def get_upstox_client() -> UpstoxClient:
    return UpstoxClient()


@lru_cache
def get_order_service() -> UpstoxOrderService:
    return UpstoxOrderService(get_upstox_client())


@lru_cache
def get_filter_registry() -> FilterRegistry:
    registry = FilterRegistry()
    for plugin in [
        VWAPFilter(),
        EMATrendFilter(),
        VolumeFilter(),
        ATRFilter(),
        MarketBreadthFilter(),
        VIXFilter(),
        SRDistanceFilter(),
    ]:
        registry.register(plugin)
    return registry


@lru_cache
def get_notification_channels() -> list:
    return [
        BrowserNotificationChannel(),
        DesktopNotificationChannel(),
        TelegramNotificationChannel(),
    ]


def create_services():
    settings = get_settings()
    client = get_upstox_client()
    market_data = UpstoxMarketDataService(client)
    from app.services.underlying_registry import build_registry_from_settings

    registry = build_registry_from_settings(settings)
    primary = registry.primary()
    option_selector = OptionSelectorService(
        strike_interval=primary.strike_interval,
        option_symbol_prefix=primary.option_symbol_prefix,
        default_lot_size=primary.default_lot_size,
    )
    return {
        "settings": settings,
        "underlying_registry": registry,
        "primary_underlying": primary,
        "upstox_client": client,
        "upstox_auth": UpstoxAuthService(client),
        "market_data": market_data,
        "order_service": get_order_service(),
        "option_selector": option_selector,
        "option_resolver": OptionResolverService(market_data, option_selector, settings),
        "lot_size_service": LotSizeService(market_data, settings),
        "risk_manager": RiskManagerService(),
        "filter_registry": get_filter_registry(),
        "notification_channels": get_notification_channels(),
    }
